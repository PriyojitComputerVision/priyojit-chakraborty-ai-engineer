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


def test_agent_uses_agent_state_context_memory_and_guardrails(monkeypatch) -> None:
    captured = {}
    checkpointer = InMemorySaver()
    monkeypatch.setattr(
        agent_module,
        "create_agent",
        lambda **kwargs: captured.update(kwargs) or kwargs,
    )

    build_resume_agent(
        Settings(openrouter_llm_api_key="not-used"),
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
        item for item in middleware if isinstance(item, SummarizationMiddleware)
    )
    assert summarization.trigger == ("tokens", 40_000)
    assert summarization.keep == ("messages", 5)
    assert sum(isinstance(item, PIIMiddleware) for item in middleware) == 3
    assert any(isinstance(item, ToolCallLimitMiddleware) for item in middleware)
    assert any(isinstance(item, ModelCallLimitMiddleware) for item in middleware)
    assert ResumeAgentContext(principal=VISITOR).principal == VISITOR
