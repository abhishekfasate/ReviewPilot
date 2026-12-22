"""Normalise, de-noise and size-limit raw tool output before it reaches the LLM.

Why this exists: PR diffs can be huge and full of generated files (lockfiles, bundles). Sending
them wastes tokens and, on small-context models, crowds out the code that matters.
"""

from __future__ import annotations

import json
import re
from typing import Any

NOISY_BASENAMES = frozenset(
    {
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "uv.lock",
        "poetry.lock",
        "Cargo.lock",
        "Gemfile.lock",
        "composer.lock",
        "go.sum",
    }
)
NOISY_DIRS = frozenset({"dist", "build", "node_modules", "__pycache__", ".next"})
NOISY_SUFFIXES = (".min.js", ".min.css", ".map", ".pyc")

_DIFF_HEADER = re.compile(r"^diff --git a/(?P<a>\S+) b/(?P<b>\S+)")
_FILE_KEYS = ("filename", "path", "file")


def is_noisy_path(path: str) -> bool:
    """True for generated/vendored files that add no review value."""
    parts = path.strip().split("/")
    if not parts or not parts[-1]:
        return False
    if parts[-1] in NOISY_BASENAMES or parts[-1].endswith(NOISY_SUFFIXES):
        return True
    return any(p in NOISY_DIRS for p in parts[:-1])


def normalize_tool_output(raw: Any) -> str:
    """MCP adapters may return str, a list of content blocks, or (content, artifact)."""
    if isinstance(raw, tuple) and raw:
        raw = raw[0]
    if isinstance(raw, str):
        return raw
    if isinstance(raw, list):
        chunks = []
        for block in raw:
            if isinstance(block, dict) and "text" in block:
                chunks.append(str(block["text"]))
            elif isinstance(block, str):
                chunks.append(block)
            else:
                chunks.append(json.dumps(block, default=str))
        return "\n".join(chunks)
    if isinstance(raw, dict | int | float | bool) or raw is None:
        return json.dumps(raw, default=str)
    return str(raw)


def _filter_json(node: Any, dropped: list[str]) -> Any:
    if isinstance(node, list):
        kept = []
        for item in node:
            path = next(
                (item[k] for k in _FILE_KEYS if isinstance(item, dict) and isinstance(item.get(k), str)),
                None,
            )
            if path and is_noisy_path(path):
                dropped.append(path)
                continue
            kept.append(_filter_json(item, dropped))
        return kept
    if isinstance(node, dict):
        return {k: _filter_json(v, dropped) for k, v in node.items()}
    return node


def _filter_diff(text: str, dropped: list[str]) -> str:
    out: list[str] = []
    skipping = False
    for line in text.splitlines():
        match = _DIFF_HEADER.match(line)
        if match:
            path = match.group("b")
            skipping = is_noisy_path(path)
            if skipping:
                dropped.append(path)
                continue
        if not skipping:
            out.append(line)
    return "\n".join(out)


def filter_noise(text: str) -> str:
    """Drop generated files from JSON file lists or unified diffs; leave other text untouched."""
    dropped: list[str] = []
    stripped = text.lstrip()
    result = text
    if stripped[:1] in "[{":
        try:
            result = json.dumps(_filter_json(json.loads(text), dropped))
        except json.JSONDecodeError:
            result = text
    if not dropped and "diff --git " in text:
        result = _filter_diff(text, dropped)
    if dropped:
        result += (
            f"\n[note: {len(dropped)} generated/vendored file(s) omitted: "
            + ", ".join(sorted(set(dropped))[:10])
            + "]"
        )
    return result


def truncate(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    omitted = len(text) - max_chars
    return (
        text[:max_chars]
        + f"\n... [TRUNCATED: {omitted} more characters omitted. Do not assume what was cut; "
        "re-query with narrower arguments (pagination or a specific path) if it matters.]"
    )


def format_tool_output(raw: Any, max_chars: int) -> str:
    return truncate(filter_noise(normalize_tool_output(raw)), max_chars)
