from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import time
from typing import Any, Mapping, Optional

import numpy as np

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

from config.logger import get_logger
from config.settings import get_project_dir
from core.ai.providers.engine_pool import local_engine_pool
from core.ai.providers.registry import register_local_provider
from core.ai.providers.spec import ProviderSpec
from core.ai.providers.tts.base import BaseTTSProvider

logger = get_logger(__name__)


def _chmod_no_group_other_write(root_path: str) -> None:
    """递归移除组与其他用户的写权限（纯 Python os.chmod 实现，严禁调用 os.system - NEW-06）"""
    for dirpath, _, filenames in os.walk(root_path, followlinks=False):
        try:
            st = os.lstat(dirpath)
            os.chmod(dirpath, st.st_mode & ~0o022)
        except OSError:
            pass
        for fname in filenames:
            fpath = os.path.join(dirpath, fname)
            try:
                if not os.path.islink(fpath):
                    fst = os.stat(fpath)
                    os.chmod(fpath, fst.st_mode & ~0o022)
            except OSError:
                pass


def _patch_melo_mps_bug() -> None:
    """修复 MeloTTS 在 macOS 下将 device='cpu' 强覆盖为 'mps' 导致的设备不匹配异常"""
    try:
        import sys

        if sys.platform != "darwin":
            return

        import torch
        from transformers import AutoModelForMaskedLM, AutoTokenizer
        import melo.text.chinese_bert as cn_bert
        import melo.text.english_bert as en_bert

        def safe_cn_get_bert_feature(text: str, word2ph: Any, device: Any = None, model_id: Any = None) -> Any:
            if model_id is None:
                model_id = os.environ.get("MELO_BERT_PATH", "hfl/chinese-roberta-wwm-ext-large")
            target_device = device if device and device != "auto" else "cpu"
            if target_device not in ("cuda", "mps"):
                target_device = "cpu"
            if model_id not in cn_bert.models:
                cn_bert.models[model_id] = AutoModelForMaskedLM.from_pretrained(model_id).to(target_device)
                cn_bert.tokenizers[model_id] = AutoTokenizer.from_pretrained(model_id)
            model = cn_bert.models[model_id]
            tokenizer = cn_bert.tokenizers[model_id]

            with torch.no_grad():
                inputs = tokenizer(text, return_tensors="pt")
                for i in inputs:
                    inputs[i] = inputs[i].to(target_device)
                res = model(**inputs, output_hidden_states=True)
                res = torch.cat(res["hidden_states"][-3:-2], -1)[0].cpu()

            phone_level_feature = [res[i].repeat(word2ph[i], 1) for i in range(len(word2ph))]
            return torch.cat(phone_level_feature, dim=0).T

        cn_bert.get_bert_feature = safe_cn_get_bert_feature

        def safe_en_get_bert_feature(text: str, word2ph: Any, device: Any = None) -> Any:
            target_device = device if device and device != "auto" else "cpu"
            if target_device not in ("cuda", "mps"):
                target_device = "cpu"
            if en_bert.model is None or next(en_bert.model.parameters()).device.type != target_device:
                en_bert.model = AutoModelForMaskedLM.from_pretrained(en_bert.model_id).to(target_device)
            with torch.no_grad():
                inputs = en_bert.tokenizer(text, return_tensors="pt")
                for i in inputs:
                    inputs[i] = inputs[i].to(target_device)
                res = en_bert.model(**inputs, output_hidden_states=True)
                res = torch.cat(res["hidden_states"][-3:-2], -1)[0].cpu()
            phone_level_feature = [res[i].repeat(word2ph[i], 1) for i in range(len(word2ph))]
            return torch.cat(phone_level_feature, dim=0).T

        en_bert.get_bert_feature = safe_en_get_bert_feature
        logger.info("已装载 macOS Apple Silicon 下 MeloTTS CPU 推理保护补丁")
    except Exception as e:
        logger.warning(f"装载 MeloTTS MPS 兼容补丁提示: {e}")


def _apply_gain_pcm16(
    raw_pcm: bytes,
    gain_db: float,
    ceiling_dbfs: float = -0.5,
) -> bytes:
    """对 16-bit 小端有符号 PCM 施加指定 dB 增益并内置软限幅保护，杜绝削波破音"""
    if not raw_pcm or len(raw_pcm) < 2 or gain_db == 0.0:
        return raw_pcm

    even_len = len(raw_pcm) & ~1
    samples = np.frombuffer(raw_pcm[:even_len], dtype="<i2").astype(np.float32)
    peak = float(np.max(np.abs(samples)))
    if peak == 0.0:
        return raw_pcm

    gain_linear = float(10.0 ** (gain_db / 20.0))
    if gain_db > 0.0:
        ceiling = 32767.0 * float(10.0 ** (ceiling_dbfs / 20.0))
        if peak * gain_linear > ceiling:
            gain_linear = ceiling / peak

    scaled = np.clip(np.round(samples * gain_linear), -32768.0, 32767.0).astype("<i2")
    out = scaled.tobytes()
    if len(raw_pcm) > even_len:
        out += raw_pcm[even_len:]
    return out


@register_local_provider("tts", ("melo",))
class MeloTTSProvider(BaseTTSProvider):
    """MeloTTS 本地离线语音合成提供者（LocalEnginePool 线程安全单例权重共享 + 异步线程池推理）"""

    TTS_PARAM_CONFIG = [
        ("ttsVolume", "volume", 0, 100, 50, int),
        ("ttsRate", "speech_rate", -100, 100, 0, int),
    ]

    def __init__(
        self,
        config: Mapping[str, Any] | ProviderSpec,
        delete_audio_file: bool = True,
    ) -> None:
        if isinstance(config, ProviderSpec):
            spec = config
            base_cfg: dict = dict(spec.config_payload)
            if spec.output_dir:
                base_cfg.setdefault("output_dir", spec.output_dir)
        else:
            spec = ProviderSpec.from_dict(config, default_model_type="tts")
            base_cfg = dict(config)

        super().__init__(base_cfg, delete_audio_file)
        self.provider_id = spec.provider_id
        cfg = spec.config_payload

        raw_model_dir = spec.model_dir or str(
            cfg.get("model_dir") or "models/MeloTTS-Chinese"
        )
        if not os.path.isabs(raw_model_dir):
            raw_model_dir = os.path.join(get_project_dir(), raw_model_dir)
        self.model_dir = raw_model_dir

        self.device = str(cfg.get("device") or "cpu")
        self.language = str(cfg.get("language") or "ZH")
        self.speaker = str(cfg.get("speaker") or "ZH")
        self.speed = float(cfg.get("speed") if cfg.get("speed") is not None else 1.0)
        raw_gain_db = cfg.get("gain_db")
        self.gain_db = float(raw_gain_db) if raw_gain_db is not None else 0.0
        self.audio_file_type = str(cfg.get("format") or "wav")

        models_root = os.path.dirname(self.model_dir)
        roberta_dir = os.path.join(models_root, "chinese-roberta-wwm-ext-large")
        if os.path.exists(roberta_dir):
            os.environ["MELO_BERT_PATH"] = roberta_dir
        multilingual_dir = os.path.join(models_root, "bert-base-multilingual-uncased")
        if os.path.exists(multilingual_dir):
            os.environ["MELO_BERT_MULTILINGUAL_PATH"] = multilingual_dir
        nltk_dir = os.path.join(models_root, "nltk_data")
        if os.path.exists(nltk_dir):
            for target_dir in ["/root/nltk_data", "/usr/share/nltk_data"]:
                try:
                    if not os.path.exists(target_dir):
                        shutil.copytree(nltk_dir, target_dir)
                        _chmod_no_group_other_write(target_dir)
                        break
                except Exception:
                    pass
            os.environ["NLTK_DATA"] = (
                "/root/nltk_data" if os.path.exists("/root/nltk_data") else nltk_dir
            )

        self._ensure_model_loaded()

    @classmethod
    def from_spec(
        cls, spec: ProviderSpec, *, delete_audio_file: bool = True
    ) -> "MeloTTSProvider":
        return cls(spec, delete_audio_file=delete_audio_file)

    def _load_and_warmup_engine(self) -> Any:
        _patch_melo_mps_bug()
        from melo.api import TTS

        config_path = os.path.join(self.model_dir, "config.json")
        ckpt_path = os.path.join(self.model_dir, "checkpoint.pth")
        if not os.path.exists(config_path) or not os.path.exists(ckpt_path):
            raise FileNotFoundError(
                f"MeloTTS 本地模型文件缺失: {self.model_dir} (必须包含 config.json 和 checkpoint.pth)"
            )

        logger.info(
            f"正在载入本地 MeloTTS 模型权重: dir={self.model_dir}, device={self.device}, lang={self.language}"
        )
        model = TTS(
            language=self.language,
            device=self.device,
            use_hf=False,
            config_path=config_path,
            ckpt_path=ckpt_path,
        )
        self._warmup_model(model)
        return model

    def _ensure_model_loaded(self) -> None:
        cache_key = f"tts:melo:{os.path.realpath(self.model_dir)}:{self.language}:{self.device}"
        self.model = local_engine_pool.get_or_load(
            cache_key, self._load_and_warmup_engine
        )
        self.speaker_id = getattr(self.model.hps.data.spk2id, self.speaker, 1)

    def warmup(self) -> None:
        if hasattr(self, "model") and self.model:
            self._warmup_model(self.model)

    def _warmup_model(self, model: Any) -> None:
        if getattr(model, "_xiaoling_warmed_up", False):
            return
        if os.getenv("VOICEAI_SKIP_MODEL_WARMUP", "0") == "1":
            logger.info("检测到 VOICEAI_SKIP_MODEL_WARMUP=1，跳过 MeloTTS 静默预热")
            return

        t0 = time.monotonic()
        speaker_id = getattr(model.hps.data.spk2id, self.speaker, 1)
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp_f:
            tmp_path = tmp_f.name
        try:
            logger.info("正在执行 MeloTTS 首次静默预热 (Warmup)...")
            model.tts_to_file(
                text="你好",
                speaker_id=speaker_id,
                output_path=tmp_path,
                speed=self.speed,
            )
            setattr(model, "_xiaoling_warmed_up", True)
            logger.info(
                f"MeloTTS 首次静默预热完成，耗时: {time.monotonic() - t0:.3f}s"
            )
        except Exception as e:
            logger.warning(f"MeloTTS 静默预热未能完全执行: {e}")
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    async def text_to_speak(
        self, text: str, output_file: Optional[str] = None
    ) -> Optional[bytes]:
        if not text or not text.strip():
            return None

        ext = (
            f".{self.audio_file_type}"
            if getattr(self, "audio_file_type", None)
            else ".wav"
        )
        target_file = (
            output_file if output_file else self.generate_filename(extension=ext)
        )
        os.makedirs(os.path.dirname(target_file), exist_ok=True)

        is_pcm_target = (
            target_file.endswith(".pcm")
            or getattr(self, "audio_file_type", "") == "pcm"
        )
        wav_file = target_file + ".tmp.wav" if is_pcm_target else target_file

        def _synthesize() -> None:
            self.model.tts_to_file(
                text=text,
                speaker_id=self.speaker_id,
                output_path=wav_file,
                speed=self.speed,
            )
            if is_pcm_target:
                from pydub import AudioSegment

                seg = AudioSegment.from_file(wav_file, format="wav")
                seg = seg.set_channels(1).set_frame_rate(16000).set_sample_width(2)
                raw_pcm = _apply_gain_pcm16(seg.raw_data, self.gain_db)
                with open(target_file, "wb") as f_out:
                    f_out.write(raw_pcm)
                try:
                    os.remove(wav_file)
                except OSError:
                    pass
            elif self.gain_db != 0.0:
                from pydub import AudioSegment

                seg = AudioSegment.from_file(wav_file, format="wav").set_sample_width(2)
                boosted_pcm = _apply_gain_pcm16(seg.raw_data, self.gain_db)
                seg._spawn(boosted_pcm).export(target_file, format="wav")

        try:
            await asyncio.to_thread(_synthesize)
        except Exception as e:
            logger.error(f"MeloTTS 本地语音合成异常: {e}", exc_info=True)
            for fpath in [target_file, wav_file]:
                if os.path.exists(fpath):
                    try:
                        os.remove(fpath)
                    except OSError:
                        pass
            raise

        if not output_file:
            def _read_and_cleanup(path: str, delete_after: bool) -> bytes:
                with open(path, "rb") as f:
                    raw = f.read()
                if delete_after and os.path.exists(path):
                    try:
                        os.remove(path)
                    except OSError:
                        pass
                return raw

            return await asyncio.to_thread(
                _read_and_cleanup, target_file, bool(self.delete_audio_file)
            )

        return None

    async def test_connection(self) -> str:
        t0 = time.monotonic()
        data = await self.text_to_speak("你好", None)
        if not data:
            raise ValueError("MeloTTS 本地合成返回空数据")
        cost_ms = (time.monotonic() - t0) * 1000.0
        return f"MeloTTS 本地语音引擎合成正常 ({len(data)} bytes, {cost_ms:.1f}ms)"
