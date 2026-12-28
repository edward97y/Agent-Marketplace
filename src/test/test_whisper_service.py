import asyncio
import io
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf
import torch
from fastapi import UploadFile

from helpers import get_settings
from services import whisper_service as whisper_module
from services.whisper_service import WhisperService


def make_wav(samples, sample_rate, subtype="FLOAT"):
    buffer = io.BytesIO()
    sf.write(buffer, samples, sample_rate, format="WAV", subtype=subtype)
    return buffer.getvalue()


def make_upload(data, filename="voice.wav"):
    return UploadFile(file=io.BytesIO(data), filename=filename)


def test_load_audio_16k_mixes_stereo_to_mono(whisper_service):
    stereo = np.stack([np.full(16000, 0.2), np.full(16000, 0.6)], axis=1)

    audio = whisper_service.load_audio_16k(make_wav(stereo, 16000))

    assert audio.ndim == 1
    assert audio.shape == (16000,)
    assert np.allclose(audio, 0.4, atol=1e-6)


def test_load_audio_16k_resamples_48k_to_16k_float32(whisper_service):
    seconds = np.arange(48000) / 48000
    tone = 0.5 * np.sin(2 * np.pi * 440 * seconds)

    audio = whisper_service.load_audio_16k(make_wav(tone, 48000))

    assert audio.dtype == np.float32
    assert audio.shape == (16000,)


def test_load_audio_16k_keeps_16k_audio_length(whisper_service):
    audio = whisper_service.load_audio_16k(make_wav(np.zeros(8000), 16000, subtype="PCM_16"))

    assert audio.dtype == np.float32
    assert audio.shape == (8000,)


@pytest.mark.parametrize(
    ("data", "filename", "message"),
    [
        (b"RIFF", "voice.txt", "Unsupported audio type '.txt'"),
        (b"RIFF", "voice", "Unsupported audio type ''"),
        (b"RIFF", "a" * 252 + ".wav", "File name is too long"),
        (b"", "voice.wav", "Audio file is empty"),
        (b"not audio at all" * 10, "voice.wav", "Could not read the audio file"),
        (make_wav(np.zeros(0), 16000), "voice.wav", "Audio file has no samples"),
        (make_wav(np.zeros((0, 2)), 48000), "voice.wav", "Audio file has no samples"),
    ],
)
def test_transcribe_rejects_bad_audio(whisper_service, data, filename, message):
    with pytest.raises(ValueError, match=message):
        asyncio.run(whisper_service.transcribe(audio=make_upload(data, filename)))


def test_transcribe_rejects_too_large_file(whisper_service, monkeypatch):
    monkeypatch.setattr(whisper_service.settings, "WHISPER_MAX_FILE_SIZE_MB", 1)
    data = b"\x00" * (1024 * 1024 + 1)

    with pytest.raises(ValueError, match="larger than 1 MB"):
        asyncio.run(whisper_service.transcribe(audio=make_upload(data)))


def test_transcribe_rejects_when_no_speech_is_recognized(whisper_service):
    whisper_service.processor.tokenizer.text = "   "

    with pytest.raises(ValueError, match="No speech was recognized"):
        asyncio.run(whisper_service.transcribe(audio=make_upload(make_wav(np.zeros(16000), 16000))))


def test_transcribe_end_to_end_with_stub_model(whisper_service):
    seconds = np.arange(48000) / 48000
    stereo = np.stack([np.sin(2 * np.pi * 220 * seconds), np.sin(2 * np.pi * 330 * seconds)], axis=1) * 0.3

    text = asyncio.run(whisper_service.transcribe(audio=make_upload(make_wav(stereo, 48000), "Voice.WAV")))

    assert text == "مرحبا بك"
    extractor = whisper_service.processor.feature_extractor
    assert extractor.sampling_rate == 16000
    assert extractor.audio.shape == (16000,)
    assert extractor.audio.dtype == np.float32
    model = whisper_service.model
    assert model.input_features.dtype == torch.float32
    assert model.input_features.shape == (1, 80, 3000)
    settings = whisper_service.settings
    assert model.kwargs == {
        "language": settings.WHISPER_LANGUAGE,
        "task": settings.WHISPER_TASK,
        "num_beams": settings.WHISPER_NUM_BEAMS,
        "max_length": settings.WHISPER_GENERATION_MAX_LENGTH,
    }


def test_load_model_merges_the_lora_adapter(monkeypatch):
    calls = {}

    class FakeMergedModel:
        def __init__(self):
            self.generation_config = SimpleNamespace(language=None, task=None, forced_decoder_ids=[[1, 50259]])
            self.device = None
            self.dtype = None
            self.evaluated = False

        def to(self, device, dtype):
            self.device = device
            self.dtype = dtype
            return self

        def eval(self):
            self.evaluated = True
            return self

    merged = FakeMergedModel()

    class FakePeftWrapper:
        def merge_and_unload(self):
            calls["merged"] = True
            return merged

    def load_processor(path):
        calls["processor"] = path
        return "processor"

    def load_base(name, dtype):
        calls["base"] = (name, dtype)
        return "base-model"

    def load_adapter(model, path):
        calls["adapter"] = (model, path)
        return FakePeftWrapper()

    adapter_path = "whisper/runs/20261209_072232_28fe1786_whisper-tiny_common_voice_15_seed-42/adapter"
    monkeypatch.setattr(get_settings(), "WHISPER_ADAPTER_PATH", adapter_path)
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    monkeypatch.setattr(whisper_module, "WhisperProcessor", SimpleNamespace(from_pretrained=load_processor))
    monkeypatch.setattr(whisper_module, "WhisperForConditionalGeneration", SimpleNamespace(from_pretrained=load_base))
    monkeypatch.setattr(whisper_module, "PeftModel", SimpleNamespace(from_pretrained=load_adapter))

    service = WhisperService()

    assert calls["processor"] == adapter_path
    assert calls["base"] == (service.settings.WHISPER_BASE_MODEL_NAME, torch.float32)
    assert calls["adapter"] == ("base-model", adapter_path)
    assert calls["merged"] is True
    assert service.processor == "processor"
    assert service.model is merged
    assert merged.device == "cpu"
    assert merged.dtype == torch.float32
    assert merged.evaluated is True
    assert merged.generation_config.language == service.settings.WHISPER_LANGUAGE
    assert merged.generation_config.task == service.settings.WHISPER_TASK
    assert merged.generation_config.forced_decoder_ids is None


def test_default_settings_use_whisper_small_without_adapter():
    settings = get_settings()

    assert settings.WHISPER_BASE_MODEL_NAME == "openai/whisper-small"
    assert settings.WHISPER_ADAPTER_PATH is None


def test_load_model_without_adapter_uses_the_base_model(monkeypatch):
    calls = {}

    class FakeBaseModel:
        def __init__(self):
            self.generation_config = SimpleNamespace(language=None, task=None, forced_decoder_ids=[[1, 50259]])
            self.device = None
            self.dtype = None

        def to(self, device, dtype):
            self.device = device
            self.dtype = dtype
            return self

        def eval(self):
            return self

    base = FakeBaseModel()

    def load_processor(path):
        calls["processor"] = path
        return "processor"

    def load_base(name, dtype):
        calls["base"] = (name, dtype)
        return base

    def load_adapter(model, path):
        calls["adapter"] = path
        raise AssertionError("no adapter should be loaded")

    monkeypatch.setattr(get_settings(), "WHISPER_ADAPTER_PATH", None)
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    monkeypatch.setattr(whisper_module, "WhisperProcessor", SimpleNamespace(from_pretrained=load_processor))
    monkeypatch.setattr(whisper_module, "WhisperForConditionalGeneration", SimpleNamespace(from_pretrained=load_base))
    monkeypatch.setattr(whisper_module, "PeftModel", SimpleNamespace(from_pretrained=load_adapter))

    service = WhisperService()

    base_name = service.settings.WHISPER_BASE_MODEL_NAME
    assert calls["processor"] == base_name
    assert calls["base"] == (base_name, torch.float32)
    assert "adapter" not in calls
    assert service.model is base
    assert base.generation_config.language == service.settings.WHISPER_LANGUAGE
    assert base.generation_config.task == service.settings.WHISPER_TASK
    assert base.generation_config.forced_decoder_ids is None
