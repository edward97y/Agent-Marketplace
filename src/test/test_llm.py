import asyncio
import logging

import pytest
from langchain_core.language_models.chat_models import BaseChatModel

from agent import llm as llm_module
from agent.llm import LLMErrorLogger


class FailingChatModel(BaseChatModel):
    message: str

    @property
    def _llm_type(self):
        return "failing"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        raise ConnectionError(self.message)


def test_fallback_error_is_logged_even_though_the_first_error_is_raised(caplog):
    primary = FailingChatModel(message="503 UNAVAILABLE", callbacks=[LLMErrorLogger(model_name="gemini")])
    fallback = FailingChatModel(message="Connection refused", callbacks=[LLMErrorLogger(model_name="ollama")])
    chain = primary.with_fallbacks([fallback])

    with caplog.at_level(logging.WARNING, logger="LLMErrorLogger"):
        with pytest.raises(ConnectionError, match="503 UNAVAILABLE"):
            asyncio.run(chain.ainvoke("hi"))

    assert "gemini failed: ConnectionError('503 UNAVAILABLE')" in caplog.text
    assert "ollama failed: ConnectionError('Connection refused')" in caplog.text


def test_gemini_and_local_llm_log_their_errors():
    settings = llm_module.settings

    assert [(type(callback), callback.model_name) for callback in llm_module.gemini_llm.callbacks] == [
        (LLMErrorLogger, settings.GEMINI_MODEL_NAME)
    ]
    assert [(type(callback), callback.model_name) for callback in llm_module.local_llm.callbacks] == [
        (LLMErrorLogger, settings.LOCAL_LLM_MODEL_NAME)
    ]
