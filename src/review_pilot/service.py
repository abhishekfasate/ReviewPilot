"""High-level API used by both the CLI and the HTTP server."""

from __future__ import annotations

from typing import Any

from langchain_groq import ChatGroq

from review_pilot.agent import ReviewAgent, ReviewResult
from review_pilot.config import Settings
from review_pilot.github_mcp import GitHubMCP


def build_llm(settings: Settings, model: str | None = None) -> ChatGroq:
    return ChatGroq(
        model=model or settings.model,
        temperature=settings.temperature,
        api_key=settings.require_groq_key(),
        max_retries=settings.llm_max_retries,  # backoff on Groq 429s
    )


async def review_pull_request(
    settings: Settings,
    owner: str,
    repo: str,
    pull_number: int,
    *,
    model: str | None = None,
    max_iterations: int | None = None,
    max_tool_chars: int | None = None,
    mcp: GitHubMCP | None = None,
) -> ReviewResult:
    mcp = mcp or GitHubMCP(settings)
    model_name = model or settings.model
    agent = ReviewAgent(
        build_llm(settings, model_name),
        await mcp.read_tools(),
        model_name=model_name,
        max_iterations=max_iterations or settings.max_iterations,
        max_tool_chars=max_tool_chars or settings.max_tool_chars,
        step_delay_seconds=settings.step_delay_seconds,
    )
    return await agent.run(owner, repo, pull_number)


async def post_review(
    settings: Settings,
    owner: str,
    repo: str,
    pull_number: int,
    body: str,
    event: str = "COMMENT",
    *,
    mcp: GitHubMCP | None = None,
) -> Any:
    mcp = mcp or GitHubMCP(settings)
    return await mcp.post_review(owner, repo, pull_number, body, event)
