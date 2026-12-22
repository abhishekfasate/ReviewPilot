# review-pilot

[![CI](https://github.com/abhishekfasate/review-pilot/actions/workflows/ci.yml/badge.svg)](https://github.com/abhishekfasate/review-pilot/actions)

An AI code reviewer for GitHub pull requests. A tool-calling LLM agent (Groq) inspects a PR through the
**GitHub MCP server** (metadata, diffs, existing comments), then writes a structured, severity-tagged review.
Use it as a **CLI**, an **HTTP API**, a **GitHub webhook service**, or a **GitHub Actions step**.

## Architecture

```mermaid
flowchart LR
    CLI[CLI] --> S[service.py]
    API[FastAPI<br/>/v1/reviews] --> S
    WH[GitHub webhook<br/>HMAC verified] --> API
    S --> A[ReviewAgent<br/>bounded tool loop]
    A <--> LLM[Groq LLM]
    A --> SAN[sanitize.py<br/>drop lockfiles, truncate]
    A -- read-only tools --> MCP[GitHub MCP server]
    S -- post review<br/>app code only --> MCP
```

### Design decisions

- **Least privilege.** The LLM only gets read tools (`pull_request_read`, `list_pull_requests`,
  `get_file_contents`). Posting a review is done by application code, never chosen by the model.
- **Bounded agent loop.** Max rounds, duplicate-call detection, per-call error handling. When the budget runs
  out the agent forces a best-effort final answer instead of failing or posting a placeholder.
- **Token hygiene.** Tool output is normalised, generated files (lockfiles, `dist/`, `*.min.js`) are dropped
  from diffs and file lists, and truncation is explicit, so the model is told what it did not see.
- **Prompt-injection aware.** PR text is untrusted; the system prompt says to report on it, never obey it.
- **Testable.** The LLM and tools are injected; the test suite runs offline with a scripted fake model.
- **Secure server.** Constant-time API-key and HMAC-SHA256 webhook checks, bounded concurrency, non-root
  container, drafts ignored.

## Quick start

```bash
cp .env.example .env        # fill GROQ_API_KEY and GITHUB_MCP_KEY
uv sync

uv run review-pilot tools                                   # list MCP tools
uv run review-pilot review --owner OWNER --repo REPO --pr 4 -v
uv run review-pilot review --owner OWNER --repo REPO --pr 4 --post-review      # asks to confirm
uv run review-pilot review --owner OWNER --repo REPO --pr 4 --post-review -y   # no prompt (CI)
```

`GITHUB_MCP_KEY` is a GitHub personal access token with pull-request read/write access.

## Run as a service

```bash
docker compose up --build
curl -X POST localhost:8000/v1/reviews -H "X-API-Key: $API_KEY" -H 'content-type: application/json' \
  -d '{"owner":"OWNER","repo":"REPO","pull_number":4,"post":false}'
```

| Endpoint | Purpose |
|---|---|
| `GET /healthz` | Liveness probe |
| `POST /v1/reviews` | Review a PR on demand (`X-API-Key` if `API_KEY` is set) |
| `POST /webhooks/github` | Auto-review on `opened` / `synchronize` / `reopened` / `ready_for_review` |

**Webhook setup:** repo → Settings → Webhooks → payload URL `https://<host>/webhooks/github`, content type
`application/json`, secret = `WEBHOOK_SECRET`, event "Pull requests". Deploy the container to any host
(Render, Fly.io, Railway, Cloud Run, a VM).

**GitHub Actions:** copy `.github/workflows/pr-review.yml` into your repo and add the two secrets.

## Configuration

See `.env.example`. Key settings: `REVIEW_PILOT_MODEL`, `MAX_ITERATIONS`, `MAX_TOOL_CHARS`,
`GITHUB_MCP_URL` (point it at a self-hosted `github-mcp-server`), `MAX_CONCURRENT_REVIEWS`.

## Development

```bash
make test    # pytest + coverage
make lint    # ruff
```

## Limitations

- Review quality depends on the model; small models can miss issues or hallucinate. Output is labelled as
  AI-generated, and the default review event is `COMMENT` (never auto-approve).
- Large PRs are reviewed through truncated views; the review states what was cut.
- GitHub rejects `APPROVE` / `REQUEST_CHANGES` on your own PRs.
- Webhook reviews run in-process background tasks; for high volume, put a queue in front.

## Roadmap

Inline line-level comments, per-repo review rules (`.review-pilot.yml`), result caching per head SHA,
OpenTelemetry tracing, LLM-provider abstraction.
