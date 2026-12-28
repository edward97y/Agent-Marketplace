import os
from types import SimpleNamespace

import numpy as np
import pytest

DUMMY_ENV = {
    "DATABASE_URL": "postgresql+asyncpg://test:test@localhost:5432/test",
    "EMBEDDING_SIZE": "1536",
    "GEMINI_API_KEY": "test-gemini-key",
    "GEMINI_MODEL_NAME": "test-gemini-model",
    "LANGSMITH_TRACING": "false",
    "LANGSMITH_API_KEY": "test-langsmith-key",
    "LANGSMITH_PROJECT": "test-project",
}

for key, value in DUMMY_ENV.items():
    os.environ.setdefault(key, value)


class FakeFeatureExtractor:
    def __init__(self):
        self.audio = None
        self.sampling_rate = None

    def __call__(self, audio, sampling_rate):
        self.audio = audio
        self.sampling_rate = sampling_rate
        return SimpleNamespace(input_features=[np.zeros((80, 3000), dtype="float32")])


class FakeTokenizer:
    def __init__(self):
        self.text = "  مرحبا بك  "

    def batch_decode(self, ids, skip_special_tokens):
        assert skip_special_tokens is True
        return [self.text]


class FakeWhisperModel:
    def __init__(self):
        self.input_features = None
        self.kwargs = None

    def generate(self, input_features, **kwargs):
        import torch

        self.input_features = input_features
        self.kwargs = kwargs
        return torch.tensor([[1, 2, 3]])


@pytest.fixture
def whisper_service(monkeypatch):
    import torch

    from services.whisper_service import WhisperService

    processor = SimpleNamespace(feature_extractor=FakeFeatureExtractor(), tokenizer=FakeTokenizer())
    model = FakeWhisperModel()
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    monkeypatch.setattr(WhisperService, "load_model", lambda self: (processor, model))
    return WhisperService()
