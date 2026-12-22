"""The review agent: a bounded tool-calling loop around a chat model.

The LLM and tools are injected, so the loop is unit-testable without network access.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool

from review_pilot.prompts import (
    FORCE_FINAL_PROMPT,
    REQUIRED_SECTIONS,
    REVIEW_FOOTER,
    SYSTEM_PROMPT,
    USER_PROMPT,
)
from review_pilot.sanitize import format_tool_output

log = logging.getLogger(__name__)


class ReviewError(RuntimeError):
    """The agent could not produce a usable review."""


@dataclass
class ReviewResult:
    body: str
    rounds: int
    tool_calls: int
    budget_exhausted: bool = False
    missing_sections: list[str] = field(default_factory=list)


def message_text(message: BaseMessage) -> str:
    """Chat models may return a str or a list of content blocks."""
    content = message.content
    if isinstance(content, str):
        return content
    parts = []
    for block in content:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict) and block.get("type", "text") == "text":
            parts.append(str(block.get("text", "")))
    return "".join(parts)


def missing_sections(review: str) -> list[str]:
    return [s for s in REQUIRED_SECTIONS if s.lower() not in review.lower()]


class ReviewAgent:
    def __init__(
        self,
        llm: BaseChatModel,
        tools: Sequence[BaseTool],
        *,
        model_name: str = "unknown",
        max_iterations: int = 10,
        max_tool_chars: int = 6000,
        step_delay_seconds: float = 0.0,
    ):
        self._llm = llm
        self._llm_with_tools = llm.bind_tools(list(tools))
        self._tools = {t.name: t for t in tools}
        self._model_name = model_name
        self._max_iterations = max_iterations
        self._max_tool_chars = max_tool_chars
        self._step_delay = step_delay_seconds

    async def _run_tool(self, name: str, args: dict[str, Any], seen: set[str]) -> str:
        tool = self._tools.get(name)
        if tool is None:
            return f"Error: tool '{name}' is not allowed or unavailable."
        signature = f"{name}:{json.dumps(args, sort_keys=True, default=str)}"
        if signature in seen:
            return (
                f"Notice: '{name}' was already called with these exact arguments. "
                "Use the earlier result or write the final review."
            )
        seen.add(signature)
        try:
            raw = await tool.ainvoke(args)
        except Exception as exc:  # tool failures are data for the model, not crashes
            log.warning("tool %s failed: %s", name, exc)
            return f"Error executing '{name}': {exc}"
        return format_tool_output(raw, self._max_tool_chars)

    async def run(self, owner: str, repo: str, pull_number: int) -> ReviewResult:
        messages: list[BaseMessage] = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=USER_PROMPT.format(owner=owner, repo=repo, pull_number=pull_number)),
        ]
        seen: set[str] = set()
        total_calls = 0

        for round_no in range(1, self._max_iterations + 1):
            response = await self._llm_with_tools.ainvoke(messages)
            messages.append(response)

            if not response.tool_calls:
                return self._finish(message_text(response), round_no, total_calls, False)

            for call in response.tool_calls:
                log.info("round %d: %s %s", round_no, call["name"], call["args"])
                output = await self._run_tool(call["name"], call["args"], seen)
                total_calls += 1
                messages.append(ToolMessage(content=output, tool_call_id=call["id"]))

            if self._step_delay > 0:
                await asyncio.sleep(self._step_delay)

        # Budget exhausted: instead of failing (or worse, posting a placeholder), ask the model
        # for a best-effort review from what it has already gathered, with no tools available.
        log.warning("tool budget of %d rounds exhausted; forcing final answer", self._max_iterations)
        messages.append(HumanMessage(content=FORCE_FINAL_PROMPT))
        final = await self._llm.ainvoke(messages)
        return self._finish(message_text(final), self._max_iterations, total_calls, True)

    def _finish(self, text: str, rounds: int, calls: int, exhausted: bool) -> ReviewResult:
        text = text.strip()
        if not text:
            raise ReviewError("Model returned an empty review.")
        missing = missing_sections(text)
        if missing:
            log.warning("review is missing sections: %s", missing)
        body = text + REVIEW_FOOTER.format(model=self._model_name)
        return ReviewResult(body, rounds, calls, exhausted, missing)
