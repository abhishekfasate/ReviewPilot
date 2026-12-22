"""Thin wrapper around the GitHub MCP server."""

from __future__ import annotations

from typing import Any

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient

from review_pilot.config import Settings

# Only these tools are ever exposed to the LLM. Write tools are deliberately excluded:
# the model can read, but only application code can post a review (least privilege).
READ_TOOLS = frozenset({"pull_request_read", "list_pull_requests", "get_file_contents"})

MAX_REVIEW_BODY_CHARS = 60_000  # GitHub's limit is 65,536


class GitHubMCP:
    def __init__(self, settings: Settings):
        self._settings = settings
        self._client = MultiServerMCPClient(
            {
                "github": {
                    "transport": "http",
                    "url": settings.github_mcp_url,
                    "headers": {"Authorization": f"Bearer {settings.require_github_token()}"},
                }
            }
        )
        self._tools: dict[str, BaseTool] | None = None

    async def tools(self) -> dict[str, BaseTool]:
        if self._tools is None:
            self._tools = {t.name: t for t in await self._client.get_tools()}
        return self._tools

    async def read_tools(self) -> list[BaseTool]:
        all_tools = await self.tools()
        selected = [t for name, t in all_tools.items() if name in READ_TOOLS]
        if not selected:
            raise RuntimeError(
                f"None of {sorted(READ_TOOLS)} found on MCP server. Available tools: {sorted(all_tools)}"
            )
        return selected

    async def list_tools(self) -> list[dict[str, Any]]:
        return [
            {"name": t.name, "description": t.description, "args_schema": t.args_schema}
            for t in (await self.tools()).values()
        ]

    async def post_review(
        self, owner: str, repo: str, pull_number: int, body: str, event: str = "COMMENT"
    ) -> Any:
        tools = await self.tools()
        tool = tools.get(self._settings.write_tool)
        if tool is None:
            raise RuntimeError(
                f"Write tool '{self._settings.write_tool}' not found on MCP server. "
                f"Available tools: {sorted(tools)}"
            )
        if len(body) > MAX_REVIEW_BODY_CHARS:
            body = body[:MAX_REVIEW_BODY_CHARS] + "\n\n_[review truncated to fit GitHub limits]_"
        return await tool.ainvoke(
            {
                "method": "create",
                "owner": owner,
                "repo": repo,
                "pullNumber": pull_number,
                "body": body,
                "event": event,
            }
        )
