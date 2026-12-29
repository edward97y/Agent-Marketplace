import io
import json
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pytest
import soundfile as sf
from fastapi import FastAPI
from fastapi.testclient import TestClient

from db.database import get_db
from models.enums.db_enum import AgentType, MessageRole
from models.message import Message
from models.schemas.messages_routes_schema import StreamToolResponse
from routes import messages_router
from services.message_service import MessageService


class FakeSession:
    def __init__(self):
        self.closed = False


class FakeStreamManager:
    def __init__(self, session):
        self.session = session
        self.error = None
        self.tool_name = None
        self.calls = []
        self.summarized = []
        self.session_open_at_end = None

    async def summarize(self, conversation_id):
        self.summarized.append(conversation_id)

    async def stream_agent(self, conversation_id, customer_id, context, company_id, agent_id, background_tasks=None):
        self.calls.append({"conversation_id": conversation_id, "customer_id": customer_id, "context": context})
        if self.tool_name is not None:
            yield StreamToolResponse(name=self.tool_name)
        yield "Hel"
        yield "lo"
        if self.error is not None:
            raise self.error
        background_tasks.add_task(self.summarize, conversation_id)
        self.session_open_at_end = not self.session.closed
        yield Message(id=uuid4(), conversation_id=conversation_id, role=MessageRole.ASSISTANT, content="Hello")


@pytest.fixture
def setup(monkeypatch, whisper_service):
    session = FakeSession()
    manager = FakeStreamManager(session)
    contents = []

    async def fake_get_db():
        try:
            yield session
        finally:
            session.closed = True

    async def fake_prepare_agent_run(self, content):
        contents.append(content)
        return manager, "context", SimpleNamespace(company_id=uuid4()), SimpleNamespace(id=uuid4(), name="AutoHub Sales Assistant")

    monkeypatch.setattr(MessageService, "prepare_agent_run", fake_prepare_agent_run)

    app = FastAPI()
    app.include_router(messages_router)
    app.dependency_overrides[get_db] = fake_get_db
    app.state.agents = {AgentType.SALES: object()}
    app.state.whisper = whisper_service

    return SimpleNamespace(client=TestClient(app), manager=manager, session=session, contents=contents)


def parse_events(body):
    events = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.split("\n"))
        events.append((fields["event"], json.loads(fields["data"])))
    return events


def make_wav():
    buffer = io.BytesIO()
    sf.write(buffer, np.zeros(16000), 16000, format="WAV")
    return buffer.getvalue()


def test_text_stream_sends_tokens_then_done(setup):
    conversation_id = uuid4()
    customer_id = uuid4()

    response = setup.client.post(
        "/messages/send/message/stream",
        json={"conversation_id": str(conversation_id), "customer_id": str(customer_id), "content": "hi"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = parse_events(response.text)
    assert [name for name, _ in events] == ["agent", "token", "token", "done"]
    assert events[0][1] == {"name": "AutoHub Sales Assistant"}
    assert events[1][1] == {"content": "Hel"}
    assert events[2][1] == {"content": "lo"}
    done = events[3][1]
    assert done["content"] == "Hello"
    assert done["role"] == "assistant"
    assert done["conversation_id"] == str(conversation_id)
    assert setup.contents == ["hi"]
    assert setup.manager.calls[0]["customer_id"] == customer_id


def test_text_stream_sends_tool_event_before_the_answer(setup):
    setup.manager.tool_name = "search_products"

    response = setup.client.post(
        "/messages/send/message/stream",
        json={"conversation_id": str(uuid4()), "customer_id": str(uuid4()), "content": "what cars do you have"},
    )

    events = parse_events(response.text)
    assert [name for name, _ in events] == ["agent", "tool", "token", "token", "done"]
    assert events[1][1] == {"name": "search_products"}


def test_text_stream_keeps_db_open_and_runs_background_tasks(setup):
    conversation_id = uuid4()

    setup.client.post(
        "/messages/send/message/stream",
        json={"conversation_id": str(conversation_id), "customer_id": str(uuid4()), "content": "hi"},
    )

    assert setup.manager.session_open_at_end is True
    assert setup.session.closed is True
    assert setup.manager.summarized == [conversation_id]


@pytest.mark.parametrize(
    ("error", "detail"),
    [
        (ValueError("Conversation not found"), "Conversation not found"),
        (RuntimeError("secret internals"), "Failed to generate a response"),
    ],
)
def test_text_stream_sends_error_event(setup, error, detail):
    setup.manager.error = error

    response = setup.client.post(
        "/messages/send/message/stream",
        json={"conversation_id": str(uuid4()), "customer_id": str(uuid4()), "content": "hi"},
    )

    assert response.status_code == 200
    events = parse_events(response.text)
    assert [name for name, _ in events] == ["agent", "token", "token", "error"]
    assert events[-1][1] == {"detail": detail}


def test_voice_stream_sends_transcription_then_tokens(setup):
    response = setup.client.post(
        "/messages/send/voice/stream",
        params={"conversation_id": str(uuid4()), "customer_id": str(uuid4())},
        files={"audio": ("voice.wav", make_wav(), "audio/wav")},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = parse_events(response.text)
    assert [name for name, _ in events] == ["transcription", "agent", "token", "token", "done"]
    assert events[0][1] == {"content": "مرحبا بك"}
    assert events[-1][1]["content"] == "Hello"
    assert setup.contents == ["مرحبا بك"]


@pytest.mark.parametrize(
    ("filename", "data", "detail"),
    [
        ("voice.txt", b"hello", "Unsupported audio type '.txt'"),
        ("voice.wav", b"not audio at all" * 10, "Could not read the audio file"),
        ("voice.wav", b"", "Audio file is empty"),
    ],
)
def test_voice_stream_rejects_bad_audio_with_400(setup, filename, data, detail):
    response = setup.client.post(
        "/messages/send/voice/stream",
        params={"conversation_id": str(uuid4()), "customer_id": str(uuid4())},
        files={"audio": (filename, data, "application/octet-stream")},
    )

    assert response.status_code == 400
    assert response.json()["detail"].startswith(detail)
    assert setup.contents == []


def test_voice_stream_requires_ids(setup):
    response = setup.client.post(
        "/messages/send/voice/stream",
        params={"conversation_id": str(uuid4())},
        files={"audio": ("voice.wav", make_wav(), "audio/wav")},
    )

    assert response.status_code == 422
