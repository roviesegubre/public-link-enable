# public-link-enable

Bridge that reads public share and research links (Gemini/ChatGPT/Claude shares, public Google Docs, GitHub pages, arXiv/web articles) and sends structured summaries and action items into **Google Chat** and **Google Tasks**.

> **Note on Google Workspace native apps:** External code cannot modify Google Chat's or Google Tasks' built-in clients directly. This repo provides both a **Python CLI / webhook bridge** and a **$0 Google Apps Script companion** (`apps_script/Code.gs`) so you can paste or send any public link and have it read into Google Chat cards and Google Tasks automatically.

## Features

- **Public Link Reader (`reader.py`)**:
  - Validates public `http://` / `https://` URLs and blocks private/loopback/local addresses (SSRF protection).
  - Classifies share/research link types (`gemini_share`, `chatgpt_share`, `claude_share`, `google_doc`, `github`, `research_paper`, `web_article`).
  - Automatically converts public Google Docs links to their plain-text export endpoint (`/export?format=txt`).
  - Extracts title, meta description, cleaned excerpt, and `TODO:` / checkbox action items, and flags JS-only or sign-in-walled pages clearly.
- **Google Chat Integration (`google_chat.py`)**:
  - Formats rich **Google Chat Card v2** payloads and posts to Google Chat Incoming Webhooks.
  - Handles incoming Google Chat App events (`handle_chat_event`) so pasting a public link in a Chat space replies with the extracted summary and optionally creates a Google Task.
- **Google Tasks Integration (`google_tasks.py`)**:
  - Creates tasks via the Google Tasks API v1 (`POST /tasks/v1/lists/{tasklist}/tasks`) with the link, summary, extracted action items, and optional due date.
- **Google Apps Script Companion (`apps_script/Code.gs`)**:
  - Native $0/month Google Workspace setup using `UrlFetchApp` and the built-in Advanced `Tasks` service.

## Quick Start (Python)

```bash
uv sync
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

### CLI Usage

Read a public link and inspect the extracted summary:

```bash
uv run python -m public_link_enable read "https://example.com/research-article"
```

Preview the exact Google Chat Card v2 and Google Tasks payloads without sending anything:

```bash
uv run python -m public_link_enable send "https://example.com/research-article" --dry-run
```

Send to Google Chat and/or Google Tasks (using environment variables):

```bash
export GOOGLE_CHAT_WEBHOOK_URL="https://chat.googleapis.com/v1/spaces/..."
export GOOGLE_TASKS_ACCESS_TOKEN="ya29...."
uv run python -m public_link_enable send "https://example.com/research-article" --chat --task --due 2026-12-31
```

Run the local webhook bridge server (`/health`, `/ingest`, `/google-chat/events`):

```bash
uv run python -m public_link_enable serve --host 127.0.0.1 --port 8080
```

## Quick Start (Google Apps Script — $0 Native Workspace Bridge)

1. Open [script.google.com](https://script.google.com) and create a new project.
2. Copy `apps_script/Code.gs` into `Code.gs`.
3. Under **Services (+)**, add **Google Tasks API** (`Tasks`).
4. (Optional) Under **Project Settings → Script Properties**, add `GOOGLE_CHAT_WEBHOOK_URL` and `GOOGLE_TASKS_LIST_ID` (defaults to `@default`).
5. Deploy as a Google Chat App (pointing to `onMessage`) or call `ingestPublicLink(url)` directly.

## Limitations

- Public links that are strictly client-side JavaScript apps or require Google/OpenAI login to view full transcripts may return limited metadata via plain HTTP fetch; the reader detects these cases and attaches a clear warning while still preserving the title and link in Google Chat and Google Tasks.
