from __future__ import annotations

from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import StructuredTool


class ScriptedLLM(FakeMessagesListChatModel):
    """Replays scripted AIMessages; bind_tools is a no-op returning itself."""

    seen: list[Any] = []

    def bind_tools(self, tools, **kwargs):  # type: ignore[override]
        return self


def make_llm(*messages: AIMessage) -> ScriptedLLM:
    return ScriptedLLM(responses=list(messages), seen=[])


def tool_call(name: str, args: dict, call_id: str = "c1") -> dict:
    return {"name": name, "args": args, "id": call_id, "type": "tool_call"}


def make_tool(name: str, result: Any, calls: list | None = None) -> StructuredTool:
    async def _fn(**kwargs: Any) -> Any:
        if calls is not None:
            calls.append(kwargs)
        if isinstance(result, Exception):
            raise result
        return result

    return StructuredTool.from_function(
        coroutine=_fn, name=name, description=name, args_schema={"type": "object", "properties": {}}
    )


GOOD_REVIEW = (
    "## Summary\nok\n## Bugs & Edge Cases\nNone found.\n"
    "## Security & Performance\nNone found.\n## Missing Tests\nNone found."
)


@pytest.fixture
def good_review() -> str:
    return GOOD_REVIEW
