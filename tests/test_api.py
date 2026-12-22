import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from review_pilot import api
from review_pilot.agent import ReviewResult
from review_pilot.config import Settings, get_settings


@pytest.fixture
def client(monkeypatch):
    settings = Settings(api_key=SecretStr("k"), webhook_secret=SecretStr("s"), _env_file=None)
    api.app.dependency_overrides[get_settings] = lambda: settings
    posted: list = []

    async def fake_review(settings, owner, repo, number, **kw):
        return ReviewResult("REVIEW", 1, 0)

    async def fake_post(settings, owner, repo, number, body, event="COMMENT", **kw):
        posted.append((owner, repo, number, body, event))

    monkeypatch.setattr(api, "review_pull_request", fake_review)
    monkeypatch.setattr(api, "post_review", fake_post)
    with TestClient(api.app) as c:
        c.posted = posted  # type: ignore[attr-defined]
        yield c
    api.app.dependency_overrides.clear()


def test_healthz(client):
    assert client.get("/healthz").json()["status"] == "ok"


def test_review_requires_api_key(client):
    body = {"owner": "o", "repo": "r", "pull_number": 1}
    assert client.post("/v1/reviews", json=body).status_code == 401
    r = client.post("/v1/reviews", json=body, headers={"X-API-Key": "k"})
    assert r.status_code == 200 and r.json()["review"] == "REVIEW" and not r.json()["posted"]


def test_review_can_post(client):
    body = {"owner": "o", "repo": "r", "pull_number": 2, "post": True}
    client.post("/v1/reviews", json=body, headers={"X-API-Key": "k"})
    assert client.posted == [("o", "r", 2, "REVIEW", "COMMENT")]


def _signed(payload: dict, secret="s"):
    raw = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return raw, sig


def _pr_payload(action="opened", draft=False):
    return {
        "action": action,
        "number": 7,
        "pull_request": {"draft": draft},
        "repository": {"name": "r", "owner": {"login": "o"}},
    }


def _post(client, payload, sig=None, event="pull_request"):
    raw, good = _signed(payload)
    return client.post(
        "/webhooks/github",
        content=raw,
        headers={"X-GitHub-Event": event, "X-Hub-Signature-256": sig or good},
    )


def test_webhook_rejects_bad_signature(client):
    assert _post(client, _pr_payload(), sig="sha256=bad").status_code == 401


def test_webhook_triggers_review_and_post(client):
    r = _post(client, _pr_payload())
    assert r.status_code == 202 and r.json()["status"] == "accepted"
    assert client.posted[0][:3] == ("o", "r", 7)


@pytest.mark.parametrize(
    "payload,event",
    [
        (_pr_payload(draft=True), "pull_request"),
        (_pr_payload(action="closed"), "pull_request"),
        (_pr_payload(), "issues"),
    ],
)
def test_webhook_ignores_irrelevant_events(client, payload, event):
    assert _post(client, payload, event=event).json()["status"] == "ignored"
    assert client.posted == []


def test_webhook_ping(client):
    assert _post(client, {"zen": "hi"}, event="ping").json() == {"status": "pong"}
