from langchain.agents.middleware import (
    ModelCallLimitMiddleware,
    PIIMiddleware,
    SummarizationMiddleware,
    ToolCallLimitMiddleware,
)
from langgraph.checkpoint.memory import InMemorySaver

import app.agent as agent_module
from app.access_control import VISITOR
from app.agent import (
    ResumeAgentContext,
    ResumeAgentState,
    build_resume_agent,
    load_resume_system_prompt,
)
from app.settings import Settings


class FakeRetriever:
    def search(self, _query: str):
        return []


def test_agent_uses_agent_state_context_memory_and_guardrails(
    monkeypatch,
) -> None:
    captured = {}
    checkpointer = InMemorySaver()
    monkeypatch.setattr(
        agent_module,
        "create_agent",
        lambda **kwargs: captured.update(kwargs) or kwargs,
    )

    build_resume_agent(
        Settings(
            openrouter_api_key_1="not-used", openrouter_key_usage_sync=False
        ),
        FakeRetriever(),
        checkpointer,
    )

    assert captured["model"].openai_api_key.get_secret_value() == "not-used"
    assert captured["model"].temperature == 0
    assert captured["system_prompt"] == load_resume_system_prompt()
    assert "only questions about" in captured["system_prompt"]
    assert "call `search_resume` exactly once" in captured["system_prompt"]
    middleware = captured["middleware"]
    assert captured["state_schema"] is ResumeAgentState
    assert captured["context_schema"] is ResumeAgentContext
    assert captured["checkpointer"] is checkpointer
    summarization = next(
        item
        for item in middleware
        if isinstance(item, SummarizationMiddleware)
    )
    assert summarization.trigger == ("tokens", 20_000)
    assert summarization.keep == ("messages", 10)
    # Card numbers only: emails and phone numbers are never redacted.
    pii = [item for item in middleware if isinstance(item, PIIMiddleware)]
    assert [item.pii_type for item in pii] == ["credit_card"]
    assert any(
        isinstance(item, ToolCallLimitMiddleware) for item in middleware
    )
    assert any(
        isinstance(item, ModelCallLimitMiddleware) for item in middleware
    )
    assert ResumeAgentContext(principal=VISITOR).principal == VISITOR


class OneHitRetriever:
    def search(self, _query: str):
        return [
            {
                "content": "Built a GraphRAG assistant on Neo4j.",
                "metadata": {"page": 1},
            }
        ]


def test_search_tool_runs_inside_the_agent_with_its_injected_runtime(
    monkeypatch,
) -> None:
    """Regression: the tool's input schema must accept LangChain's injected
    `runtime`; a strict schema made every search fail before it ran."""
    from langchain_core.messages import AIMessage
    from langgraph.graph import START, MessagesState, StateGraph
    from langgraph.prebuilt import ToolNode

    captured = {}
    monkeypatch.setattr(
        agent_module,
        "create_agent",
        lambda **kwargs: captured.update(kwargs) or kwargs,
    )
    build_resume_agent(
        Settings(
            openrouter_api_key_1="not-used", openrouter_key_usage_sync=False
        ),
        OneHitRetriever(),
    )
    (search_tool,) = captured["tools"]
    graph = StateGraph(MessagesState, context_schema=ResumeAgentContext)
    graph.add_node("tools", ToolNode([search_tool], handle_tool_errors=False))
    graph.add_edge(START, "tools")
    call = {
        "name": "search_resume",
        "args": {"query": "  RAG projects  "},
        "id": "call-1",
    }
    result = graph.compile().invoke(
        {"messages": [AIMessage(content="", tool_calls=[call])]},
        context=ResumeAgentContext(principal=VISITOR),
    )
    output = result["messages"][-1].content
    assert "[S1] [Resume page 1]" in output
    assert "GraphRAG" in output
