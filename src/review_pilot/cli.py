"""Command-line interface: `review-pilot review|tools|serve`."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys

from review_pilot.agent import ReviewError
from review_pilot.config import Settings, get_settings
from review_pilot.github_mcp import GitHubMCP
from review_pilot.service import post_review, review_pull_request

EXIT_OK, EXIT_ERROR = 0, 1


def build_parser(defaults: Settings) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="review-pilot", description="AI pull-request reviewer (GitHub MCP + Groq)."
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Log each tool call")
    sub = parser.add_subparsers(dest="command", required=True)

    review = sub.add_parser("review", help="Review a pull request")
    review.add_argument("--owner", required=True, help="Repository owner/org")
    review.add_argument("--repo", required=True, help="Repository name")
    review.add_argument("--pr", required=True, type=int, help="Pull request number")
    review.add_argument("--model", default=defaults.model, help="Groq model name")
    review.add_argument("--max-rounds", type=int, default=defaults.max_iterations)
    review.add_argument("--max-tool-chars", type=int, default=defaults.max_tool_chars)
    review.add_argument("--post-review", action="store_true", help="Post the review to GitHub")
    review.add_argument("--event", default="COMMENT", choices=["COMMENT", "APPROVE", "REQUEST_CHANGES"])
    review.add_argument("--write-tool", default=defaults.write_tool)
    review.add_argument("-y", "--yes", action="store_true", help="Skip the confirmation prompt")
    review.add_argument("--json", action="store_true", help="Emit a JSON result instead of text")

    sub.add_parser("tools", help="List tools exposed by the GitHub MCP server")

    serve = sub.add_parser("serve", help="Run the HTTP API / webhook server")
    serve.add_argument("--host", default="0.0.0.0")  # noqa: S104 - container default
    serve.add_argument("--port", type=int, default=8000)
    return parser


def _confirm(owner: str, repo: str, pr: int, event: str) -> bool:
    if not sys.stdin.isatty():
        return False
    answer = input(f"\nPost this review ({event}) to {owner}/{repo}#{pr}? [y/N]: ")
    return answer.strip().lower() in {"y", "yes"}


async def _review(args: argparse.Namespace, settings: Settings) -> int:
    settings.write_tool = args.write_tool
    mcp = GitHubMCP(settings)
    result = await review_pull_request(
        settings,
        args.owner,
        args.repo,
        args.pr,
        model=args.model,
        max_iterations=args.max_rounds,
        max_tool_chars=args.max_tool_chars,
        mcp=mcp,
    )
    if args.json:
        print(json.dumps(result.__dict__, indent=2))
    else:
        print(result.body)
    if result.budget_exhausted:
        print("warning: tool budget exhausted; review is best-effort.", file=sys.stderr)

    if args.post_review:
        if not (args.yes or _confirm(args.owner, args.repo, args.pr, args.event)):
            print("Skipped posting review.", file=sys.stderr)
            return EXIT_OK
        await post_review(settings, args.owner, args.repo, args.pr, result.body, args.event, mcp=mcp)
        print(f"Posted review to {args.owner}/{args.repo}#{args.pr}.", file=sys.stderr)
    return EXIT_OK


async def _tools(settings: Settings) -> int:
    print(json.dumps(await GitHubMCP(settings).list_tools(), indent=2, default=str))
    return EXIT_OK


def main(argv: list[str] | None = None) -> None:
    settings = get_settings()
    args = build_parser(settings).parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else getattr(logging, settings.log_level.upper()),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    for noisy in ("httpx", "httpcore", "mcp"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    if args.command == "serve":
        import uvicorn

        uvicorn.run("review_pilot.api:app", host=args.host, port=args.port)
        return

    try:
        if args.command == "tools":
            code = asyncio.run(_tools(settings))
        else:
            code = asyncio.run(_review(args, settings))
    except (ValueError, RuntimeError, ReviewError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        code = EXIT_ERROR
    raise SystemExit(code)


if __name__ == "__main__":
    main()
