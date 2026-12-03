import os
import wave
from types import SimpleNamespace

import numpy as np
import pytest

from core.ai.providers.tts.melo import MeloTTSProvider, _apply_gain_pcm16


def _make_sine_wav(path: str, peak_amp: int, sample_rate: int = 44100, duration_sec: float = 0.2) -> None:
    t = np.linspace(0.0, duration_sec, int(sample_rate * duration_sec), endpoint=False)
    samples = np.round(np.sin(2.0 * np.pi * 440.0 * t) * peak_amp).astype("<i2")
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(samples.tobytes())


def test_apply_gain_pcm16_zero_gain_is_noop():
    samples = np.array([0, -1200, 4045, -3500], dtype="<i2")
    raw = samples.tobytes()
    assert _apply_gain_pcm16(raw, 0.0) == raw


def test_apply_gain_pcm16_boosts_low_signal():
    samples = np.array([0, -2000, 4045, -1500], dtype="<i2")
    boosted_bytes = _apply_gain_pcm16(samples.tobytes(), 15.0)
    boosted = np.frombuffer(boosted_bytes, dtype="<i2")

    expected_scale = 10.0 ** (15.0 / 20.0)
    assert np.max(np.abs(boosted)) == pytest.approx(round(4045 * expected_scale), abs=2)


def test_apply_gain_pcm16_ceiling_prevents_hard_clipping():
    # 峰值 8000 若直接施加 +15dB (5.62x) 会达 44987 超出 int16 上限，应平滑限幅在 -0.5 dBFS (~30934)
    samples = np.array([0, 4000, -8000, 2000], dtype="<i2")
    boosted_bytes = _apply_gain_pcm16(samples.tobytes(), 15.0, ceiling_dbfs=-0.5)
    boosted = np.frombuffer(boosted_bytes, dtype="<i2")

    expected_ceiling = 32767.0 * (10.0 ** (-0.5 / 20.0))
    assert np.max(np.abs(boosted)) == pytest.approx(round(expected_ceiling), abs=2)
    # 验证句内半幅样本依然维持严格 1:2 动态比例（未发生削平失真）
    assert abs(int(boosted[1])) == pytest.approx(abs(int(boosted[2])) // 2, abs=2)


def test_apply_gain_pcm16_negative_gain_attenuates():
    samples = np.array([10000, -10000], dtype="<i2")
    attenuated = np.frombuffer(_apply_gain_pcm16(samples.tobytes(), -6.0), dtype="<i2")
    expected = round(10000 * (10.0 ** (-6.0 / 20.0)))
    assert abs(int(attenuated[0])) == pytest.approx(expected, abs=2)


@pytest.mark.asyncio
async def test_melo_provider_text_to_speak_applies_configured_gain_pcm_and_wav(monkeypatch, tmp_path):
    fake_model = SimpleNamespace(
        hps=SimpleNamespace(data=SimpleNamespace(spk2id=SimpleNamespace(ZH=1))),
        tts_to_file=lambda text, speaker_id, output_path, speed: _make_sine_wav(
            output_path, peak_amp=4000, sample_rate=44100
        ),
    )

    def _mock_ensure_loaded(self):
        self.model = fake_model
        self.speaker_id = 1

    monkeypatch.setattr(MeloTTSProvider, "_ensure_model_loaded", _mock_ensure_loaded)

    # 1. 验证 PCM 输出模式下的 gain_db 放大
    pcm_provider = MeloTTSProvider(
        {
            "output_dir": str(tmp_path),
            "format": "pcm",
            "gain_db": 15.0,
        },
        delete_audio_file=False,
    )
    assert pcm_provider.gain_db == 15.0

    pcm_out = os.path.join(tmp_path, "out.pcm")
    await pcm_provider.text_to_speak("测试语音增益", pcm_out)
    with open(pcm_out, "rb") as f:
        pcm_samples = np.frombuffer(f.read(), dtype="<i2")
    assert np.max(np.abs(pcm_samples)) > 20000

    # 2. 验证 WAV 输出模式下的 gain_db 放大
    wav_provider = MeloTTSProvider(
        {
            "output_dir": str(tmp_path),
            "format": "wav",
            "gain_db": 15.0,
        },
        delete_audio_file=False,
    )
    wav_out = os.path.join(tmp_path, "out.wav")
    await wav_provider.text_to_speak("测试语音增益", wav_out)
    with wave.open(wav_out, "rb") as wf:
        wav_samples = np.frombuffer(wf.readframes(wf.getnframes()), dtype="<i2")
    assert np.max(np.abs(wav_samples)) > 20000
