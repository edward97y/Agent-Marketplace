import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage

from models.enums.db_enum import MessageRole, RunStatus
from models.message import Message
from models.schemas.messages_routes_schema import MessageResponse, StreamToolResponse
from services import agent_service as agent_module
from services.agent_service import SUMMARY_THRESHOLD, AgentServiceManger


class FakeDb:
    def __init__(self):
        self.added = []
        self.commits = 0

    def add(self, obj):
        obj.id = obj.id or uuid4()
        self.added.append(obj)

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        pass


class FakeAgent:
    def __init__(self, items, error=None):
        self.items = items
        self.error = error
        self.state = None
        self.context = None
        self.stream_mode = None

    async def astream(self, state, context=None, stream_mode=None):
        self.state = state
        self.context = context
        self.stream_mode = stream_mode
        for item in self.items:
            yield item
        if self.error is not None:
            raise self.error


class FakeAgentRunService:
    runs = []

    def __init__(self, db):
        self.db = db

    async def save_agent_runs_by_conversation_id(self, conversation_id, agent_id, status):
        run = SimpleNamespace(id=uuid4(), conversation_id=conversation_id, agent_id=agent_id, status=status)
        FakeAgentRunService.runs.append(run)
        return run

    async def update_agent_runs_by_conversation_id(self, agent_runs, status):
        agent_runs.status = status
        return agent_runs


class FakeMemoryService:
    async def get_memory(self, info):
        return None


class FakeMessageDBService:
    def __init__(self, history):
        self.history = history

    async def get_messages_after(self, conversation_id, last_message_id):
        return self.history


def make_history(conversation_id, count):
    return [
        MessageResponse(id=uuid4(), conversation_id=conversation_id, role=MessageRole.USER, content=f"hi {index}")
        for index in range(count)
    ]


def make_manager(agent, conversation_id, history_count=1):
    manager = AgentServiceManger(agent=agent, db=FakeDb())
    manager.memory_service = FakeMemoryService()
    manager.message_service = FakeMessageDBService(make_history(conversation_id, history_count))
    return manager


async def collect(stream):
    return [item async for item in stream]


def stream_items(final_content):
    return [
        ("values", {"messages": [HumanMessage(content="hi 0")]}),
        ("messages", (AIMessageChunk(content="Hel"), {"langgraph_node": "chat"})),
        ("messages", (AIMessageChunk(content=""), {"langgraph_node": "chat"})),
        ("messages", (ToolMessage(content="tool output", tool_call_id="call-1"), {"langgraph_node": "tools"})),
        ("messages", (AIMessageChunk(content=[{"type": "text", "text": "lo there"}]), {"langgraph_node": "chat"})),
        ("values", {"messages": [HumanMessage(content="hi 0"), AIMessage(content=final_content)]}),
    ]


@pytest.fixture(autouse=True)
def fake_agent_runs(monkeypatch):
    FakeAgentRunService.runs = []
    monkeypatch.setattr(agent_module, "AgentRunService", FakeAgentRunService)


def run_stream(manager, conversation_id, background_tasks=None):
    return asyncio.run(
        collect(
            manager.stream_agent(
                conversation_id=conversation_id,
                customer_id=uuid4(),
                context="context",
                company_id=uuid4(),
                agent_id=uuid4(),
                background_tasks=background_tasks,
            )
        )
    )


def test_stream_agent_yields_chat_tokens_then_the_saved_message():
    conversation_id = uuid4()
    agent = FakeAgent(stream_items("Hello there"))
    manager = make_manager(agent, conversation_id)

    items = run_stream(manager, conversation_id)

    assert items[:-1] == ["Hel", "lo there"]
    saved = items[-1]
    assert isinstance(saved, Message)
    assert saved.content == "Hello there"
    assert saved.role == MessageRole.ASSISTANT
    assert saved.conversation_id == conversation_id
    assert manager.db.added == [saved]

    run = FakeAgentRunService.runs[0]
    assert run.status == RunStatus.COMPLETED
    assert agent.stream_mode == ["messages", "values"]
    assert agent.context == "context"
    assert agent.state["agent_runs_id"] == run.id
    assert agent.state["messages"] == [HumanMessage(content="hi 0")]
    assert agent.state["summary"] is None


def test_stream_agent_yields_the_tool_name_when_the_chat_node_calls_a_tool():
    conversation_id = uuid4()
    tool_call = AIMessageChunk(
        content="",
        tool_call_chunks=[{"name": "search_products", "args": "{}", "id": "call-1", "index": 0}],
    )
    items = [
        ("messages", (tool_call, {"langgraph_node": "chat"})),
        ("messages", (AIMessageChunk(content="", tool_call_chunks=[{"name": None, "args": "", "id": None, "index": 0}]), {"langgraph_node": "chat"})),
        ("messages", (ToolMessage(content="3 cars", tool_call_id="call-1", name="search_products"), {"langgraph_node": "tools"})),
        ("messages", (AIMessageChunk(content="We have 3 cars"), {"langgraph_node": "chat"})),
        ("values", {"messages": [HumanMessage(content="hi 0"), AIMessage(content="We have 3 cars")]}),
    ]
    manager = make_manager(FakeAgent(items), conversation_id)

    streamed = run_stream(manager, conversation_id)

    assert streamed[0] == StreamToolResponse(name="search_products")
    assert streamed[1] == "We have 3 cars"
    assert isinstance(streamed[2], Message)
    assert len(streamed) == 3


def test_stream_agent_saves_the_last_message_not_the_streamed_text():
    conversation_id = uuid4()
    manager = make_manager(FakeAgent(stream_items("Final answer")), conversation_id)

    items = run_stream(manager, conversation_id)

    assert items[-1].content == "Final answer"


def test_stream_agent_marks_the_run_failed_on_error():
    conversation_id = uuid4()
    agent = FakeAgent(stream_items("unused")[:2], error=RuntimeError("llm is down"))
    manager = make_manager(agent, conversation_id)

    received = []

    async def consume():
        async for item in manager.stream_agent(
            conversation_id=conversation_id,
            customer_id=uuid4(),
            context=None,
            company_id=uuid4(),
            agent_id=uuid4(),
        ):
            received.append(item)

    with pytest.raises(RuntimeError, match="llm is down"):
        asyncio.run(consume())

    assert received == ["Hel"]
    assert FakeAgentRunService.runs[0].status == RunStatus.FAILED
    assert manager.db.added == []


def test_stream_agent_schedules_summary_when_history_is_long():
    conversation_id = uuid4()
    manager = make_manager(FakeAgent(stream_items("ok")), conversation_id, history_count=SUMMARY_THRESHOLD - 1)
    background_tasks = BackgroundTasks()

    run_stream(manager, conversation_id, background_tasks=background_tasks)

    assert len(background_tasks.tasks) == 1
    assert background_tasks.tasks[0].func == manager.summarize_if_needed
    assert background_tasks.tasks[0].args == (conversation_id,)


def test_stream_agent_skips_summary_when_history_is_short():
    conversation_id = uuid4()
    manager = make_manager(FakeAgent(stream_items("ok")), conversation_id, history_count=2)
    background_tasks = BackgroundTasks()

    run_stream(manager, conversation_id, background_tasks=background_tasks)

    assert background_tasks.tasks == []
