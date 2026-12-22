# GitHub PR Reviewer – Setup & Execution Guide

This project supports two ways to review GitHub Pull Requests:

1. **Manual Review:** Execute a command to review a specific PR.
2. **Automatic Review:** Run a FastAPI server and configure a GitHub webhook to automatically review PRs whenever they are created or updated.

---

## 1. Prerequisites

Make sure you have:

- Python and `uv` installed.
- GitHub Personal Access Token.
- Groq API Key.
- GitHub MCP configured in the project.
- A working `.env` file.

### Environment Variables

Configure the following variables in your `.env` file:

```env
GROQ_API_KEY=your_groq_api_key
GITHUB_MCP_KEY=your_github_token
WEBHOOK_SECRET=your_generated_webhook_secret

LOG_LEVEL=INFO
AUTO_POST_WEBHOOK_REVIEWS=true
```

**Purpose:**

| Variable | Description |
|---|---|
| `GROQ_API_KEY` | Authenticates with Groq LLM. |
| `GITHUB_MCP_KEY` | Authenticates with GitHub MCP server. |
| `WEBHOOK_SECRET` | Validates incoming GitHub webhook signatures. |
| `LOG_LEVEL` | Controls application logging verbosity. |
| `AUTO_POST_WEBHOOK_REVIEWS` | Enables automatic review posting. |

Note: `AUTO_POST_WEBHOOK_REVIEWS` defaults to `True` in the current configuration, so explicitly setting it is optional.

---

# 2. Manual PR Review

Use this command to review a specific Pull Request manually.

```bash
uv run review-pilot review \
  --owner usename \
  --repo repoName \
  --pr prNumber \
  -v \
  --post-review
```

### Command Arguments

| Argument | Description |
|---|---|
| `review` | Executes the manual PR review command. |
| `--owner` | GitHub repository owner. |
| `--repo` | Repository name. |
| `--pr` | Pull Request number. |
| `-v` | Enables verbose INFO-level logging. |
| `--post-review` | Posts the generated review to GitHub. |

To skip the interactive confirmation before posting:

```bash
uv run review-pilot review \
  --owner username \
  --repo repoName \
  --pr prNumber \
  -v \
  --post-review \
  -y
```

### Other useful command

List all available GitHub MCP tools:

```bash
uv run review-pilot tools
```

---

# 3. Configure Automatic PR Review Using GitHub Webhooks

Instead of manually executing the review command every time, we can configure GitHub Webhooks to trigger the AI reviewer automatically.

### Step 1: Install ngrok

ngrok exposes your locally running FastAPI server through a public HTTPS URL.

Install it using Homebrew:

```bash
brew install ngrok
```

### Step 2: Create an ngrok Account

1. Visit https://ngrok.com/
2. Create a free account and log in.
3. Open the ngrok dashboard.
4. Navigate to your authentication token page: https://dashboard.ngrok.com/get-started/your-authtoken
5. Copy your authentication token.

Configure ngrok in your terminal:

```bash
ngrok config add-authtoken YOUR_AUTH_TOKEN
```

This authentication step is required only once per ngrok configuration.

### Step 3: Generate a Webhook Secret

Generate a random secret using OpenSSL:

```bash
openssl rand -hex 32
```

Copy the generated secret.

Add it to your project's `.env` file:

```env
WEBHOOK_SECRET=your_generated_secret
```

**Important:** Keep this same secret for both GitHub and your FastAPI application.
