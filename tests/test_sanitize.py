import json

import pytest

from review_pilot.sanitize import (
    filter_noise,
    format_tool_output,
    is_noisy_path,
    normalize_tool_output,
    truncate,
)


@pytest.mark.parametrize(
    "path,expected",
    [
        ("uv.lock", True),
        ("frontend/package-lock.json", True),
        ("dist/app.js", True),
        ("web/static/app.min.js", True),
        ("src/app.py", False),
        ("src/rebuild/core.py", False),  # 'build/' substring must not match 'rebuild/'
        ("docs/build_notes.md", False),
    ],
)
def test_is_noisy_path(path, expected):
    assert is_noisy_path(path) is expected


def test_normalize_handles_content_blocks_and_tuples():
    assert normalize_tool_output([{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]) == "a\nb"
    assert normalize_tool_output(("body", {"artifact": 1})) == "body"
    assert normalize_tool_output({"k": 1}) == '{"k": 1}'


def test_filter_drops_noisy_files_from_json_lists():
    raw = json.dumps([{"filename": "uv.lock", "patch": "x"}, {"filename": "src/a.py", "patch": "y"}])
    out = filter_noise(raw)
    assert "src/a.py" in out and '"patch": "x"' not in out
    assert "uv.lock" in out  # mentioned in the omission note only
    assert "omitted" in out


def test_filter_drops_whole_noisy_diff_blocks_but_keeps_code_mentioning_build():
    diff = (
        "diff --git a/uv.lock b/uv.lock\n+lots\n+of\n+noise\n"
        "diff --git a/src/a.py b/src/a.py\n+path = 'build/out'\n"
    )
    out = filter_noise(diff)
    assert "+lots" not in out
    assert "+path = 'build/out'" in out


def test_truncate_marks_cut():
    out = truncate("x" * 100, 10)
    assert out.startswith("x" * 10) and "TRUNCATED: 90" in out
    assert truncate("short", 10) == "short"


def test_format_pipeline():
    assert format_tool_output([{"text": "hello"}], 100) == "hello"
