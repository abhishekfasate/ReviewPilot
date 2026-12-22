import pytest
from langchain_core.messages import AIMessage

from review_pilot.agent import ReviewAgent, ReviewError
from tests.conftest import GOOD_REVIEW, make_llm, make_tool, tool_call


async def test_happy_path_calls_tool_then_returns_review():
    calls: list = []
    tool = make_tool("pull_request_read", "PR body", calls)
    llm = make_llm(
        AIMessage(content="", tool_calls=[tool_call("pull_request_read", {"method": "get"})]),
        AIMessage(content=GOOD_REVIEW),
    )
    result = await ReviewAgent(llm, [tool], model_name="m").run("o", "r", 1)
    assert calls == [{"method": "get"}]
    assert result.rounds == 2 and result.tool_calls == 1
    assert not result.budget_exhausted and not result.missing_sections
    assert "Automated review" in result.body


async def test_duplicate_calls_are_not_reexecuted():
    calls: list = []
    tool = make_tool("pull_request_read", "x", calls)
    same = tool_call("pull_request_read", {"method": "get"})
    llm = make_llm(
        AIMessage(content="", tool_calls=[same]),
        AIMessage(content="", tool_calls=[{**same, "id": "c2"}]),
        AIMessage(content=GOOD_REVIEW),
    )
    await ReviewAgent(llm, [tool]).run("o", "r", 1)
    assert len(calls) == 1


async def test_unknown_tool_and_tool_errors_do_not_crash():
    tool = make_tool("pull_request_read", RuntimeError("boom"))
    llm = make_llm(
        AIMessage(
            content="",
            tool_calls=[
                tool_call("delete_everything", {}, "a"),
                tool_call("pull_request_read", {}, "b"),
            ],
        ),
        AIMessage(content=GOOD_REVIEW),
    )
    result = await ReviewAgent(llm, [tool]).run("o", "r", 1)
    assert result.tool_calls == 2


async def test_budget_exhaustion_forces_final_review_instead_of_failing():
    tool = make_tool("pull_request_read", "x")
    looping = AIMessage(content="", tool_calls=[tool_call("pull_request_read", {"p": 1})])
    llm = make_llm(looping, looping, AIMessage(content=GOOD_REVIEW))
    result = await ReviewAgent(llm, [tool], max_iterations=2).run("o", "r", 1)
    assert result.budget_exhausted
    assert "## Summary" in result.body  # a real review, never a placeholder string


async def test_missing_sections_are_reported():
    llm = make_llm(AIMessage(content="## Summary\nonly this"))
    result = await ReviewAgent(llm, [make_tool("pull_request_read", "")]).run("o", "r", 1)
    assert "Missing Tests" in result.missing_sections


async def test_empty_review_raises():
    llm = make_llm(AIMessage(content="   "))
    with pytest.raises(ReviewError):
        await ReviewAgent(llm, [make_tool("pull_request_read", "")]).run("o", "r", 1)


async def test_list_content_blocks_are_flattened():
    llm = make_llm(AIMessage(content=[{"type": "text", "text": GOOD_REVIEW}]))
    result = await ReviewAgent(llm, [make_tool("pull_request_read", "")]).run("o", "r", 1)
    assert "## Summary" in result.body
