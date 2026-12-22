"""HTTP interface: on-demand reviews and a GitHub webhook receiver."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import secrets
from typing import Literal

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

from review_pilot import __version__
from review_pilot.agent import ReviewError
from review_pilot.config import Settings, get_settings
from review_pilot.service import post_review, review_pull_request

log = logging.getLogger("review_pilot.api")

app = FastAPI(title="review-pilot", version=__version__)

# Bounds concurrent LLM work so a burst of webhooks can't trip provider rate limits.
_semaphore: asyncio.Semaphore | None = None
REVIEW_ACTIONS = {"opened", "synchronize", "reopened", "ready_for_review"}


def _sem(settings: Settings) -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(settings.max_concurrent_reviews)
    return _semaphore


class ReviewRequest(BaseModel):
    owner: str = Field(min_length=1)
    repo: str = Field(min_length=1)
    pull_number: int = Field(gt=0)
    post: bool = False
    event: Literal["COMMENT", "APPROVE", "REQUEST_CHANGES"] = "COMMENT"


class ReviewResponse(BaseModel):
    review: str
    rounds: int
    tool_calls: int
    budget_exhausted: bool
    missing_sections: list[str]
    posted: bool


def require_api_key(
    x_api_key: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> None:
    if settings.api_key is None:
        return
    expected = settings.api_key.get_secret_value()
    if not x_api_key or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.post("/v1/reviews", response_model=ReviewResponse, dependencies=[Depends(require_api_key)])
async def create_review(req: ReviewRequest, settings: Settings = Depends(get_settings)) -> ReviewResponse:
    async with _sem(settings):
        try:
            result = await review_pull_request(settings, req.owner, req.repo, req.pull_number)
            if req.post:
                await post_review(settings, req.owner, req.repo, req.pull_number, result.body, req.event)
        except ValueError as exc:  # missing credentials etc.
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        except ReviewError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except Exception:
            log.exception("review failed")
            raise HTTPException(status_code=502, detail="Upstream failure; see server logs") from None
    return ReviewResponse(
        review=result.body,
        posted=req.post,
        **{k: getattr(result, k) for k in ("rounds", "tool_calls", "budget_exhausted", "missing_sections")},
    )


def verify_signature(secret: str, body: bytes, signature_header: str | None) -> bool:
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)


async def _review_and_post(settings: Settings, owner: str, repo: str, number: int) -> None:
    try:
        async with _sem(settings):
            result = await review_pull_request(settings, owner, repo, number)
            if settings.auto_post_webhook_reviews:
                await post_review(settings, owner, repo, number, result.body)
        log.info("reviewed %s/%s#%d (rounds=%d)", owner, repo, number, result.rounds)
    except Exception:
        log.exception("webhook review failed for %s/%s#%d", owner, repo, number)


@app.post("/webhooks/github", status_code=202)
async def github_webhook(
    request: Request,
    background: BackgroundTasks,
    x_github_event: str | None = Header(default=None),
    x_hub_signature_256: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    if settings.webhook_secret is None:
        raise HTTPException(status_code=503, detail="WEBHOOK_SECRET is not configured")
    body = await request.body()
    if not verify_signature(settings.webhook_secret.get_secret_value(), body, x_hub_signature_256):
        raise HTTPException(status_code=401, detail="Invalid signature")

    if x_github_event == "ping":
        return {"status": "pong"}
    if x_github_event != "pull_request":
        return {"status": "ignored", "reason": f"event {x_github_event}"}

    payload = json.loads(body)
    pr = payload.get("pull_request", {})
    if payload.get("action") not in REVIEW_ACTIONS:
        return {"status": "ignored", "reason": f"action {payload.get('action')}"}
    if pr.get("draft"):
        return {"status": "ignored", "reason": "draft"}

    repo = payload["repository"]
    background.add_task(_review_and_post, settings, repo["owner"]["login"], repo["name"], payload["number"])
    return {"status": "accepted"}
