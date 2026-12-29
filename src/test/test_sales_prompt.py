import pytest

from agent.prompt.sales_prompt import SYSTEM_PROMPT
from agent.tools.action_tools import cancel_order, create_order
from agent.tools.rag_tools import rag_search
from agent.tools.search_tools import search_orders, search_products


def section(title):
    start = SYSTEM_PROMPT.index(f"## {title}\n")
    end = SYSTEM_PROMPT.find("\n## ", start + 1)
    return SYSTEM_PROMPT[start:end]


@pytest.mark.parametrize("message", ["hi", "مرحبا", "السلام عليكم", "ازيك", "شكرا", "مع السلامة", "انت مين؟"])
def test_prompt_answers_small_talk_without_tools(message):
    tools = section("Tools")

    assert "without calling any tool" in tools
    assert f'"{message}"' in tools


def test_prompt_maps_each_tool_to_what_the_customer_asked():
    tools = section("Tools")

    for tool in (search_products, search_orders, create_order, cancel_order, rag_search):
        assert f"`{tool.name}`" in tools
    assert "Never call `search_orders` unless the customer asks about their orders" in tools
    assert "Never call `search_products` unless the customer asks about products" in tools


def test_prompt_keeps_greetings_tool_free_after_product_talk():
    assert "even when earlier messages in the conversation were about products or orders" in section("Tools")


def test_prompt_replies_in_the_customer_dialect():
    language = section("Language")

    assert "Egyptian Arabic" in language
    assert "Do not answer Egyptian Arabic in formal Modern Standard Arabic" in language
    assert "plain, friendly English" in language
    assert "Never convert currencies" in language


def test_prompt_asks_again_when_a_voice_message_is_unclear():
    voice = section("Voice Messages")

    assert "speech recognition" in voice
    assert "do not call any tool" in voice
    assert "ممكن تعيدها أو تكتبها" in voice


@pytest.mark.parametrize("tool", [search_products, search_orders])
def test_search_tools_say_when_not_to_use_them(tool):
    assert "Do not use it for greetings, thanks, small talk" in tool.description
