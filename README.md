# public-link-enable

Bridge that reads public share and research links—including **JavaScript-rendered Gemini share links (`https://share.gemini.google/...`)**, ChatGPT/Claude shares, public Google Docs, GitHub pages, and arXiv/web articles—and routes them into **Google Drive (full Google Doc archive)**, **Google Chat**, and **Google Tasks**.

## Why Playwright + Google Drive?

- `share.gemini.google/...` redirects to an Angular/Wiz app (`gemini.google.com/share/...`) whose conversation text is rendered **client-side in JavaScript**. Plain HTTP fetchers (`urllib`, `curl`, Apps Script `UrlFetchApp`) only see the empty shell.
- **Playwright headless Chromium (`browser_fetcher.py`)** renders the page, extracts the full User/Gemini conversation turns into clean Markdown, and preserves long threads.
- **Google Drive archiving (`google_drive.py`)** saves the full Markdown as a native **Google Doc** so long conversations never hit Google Tasks' 8,192-character limit and can be read natively by other Gemini chats, Gemini Tasks, and NotebookLM.

## Quick Start (Python + Playwright)

```bash
uv sync --extra browser
uv run playwright install chromium   # skip if system chromium/google-chrome is installed
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

### CLI Usage

Read a `share.gemini.google` link and print clean Markdown:

```bash
uv run python -m public_link_enable read "https://share.gemini.google/me3qRX5WK5oo" --markdown
```

Preview the Google Drive Markdown + Google Chat Card v2 + Google Tasks payloads without sending anything:

```bash
uv run python -m public_link_enable send "https://share.gemini.google/me3qRX5WK5oo" --drive --chat --task --dry-run
```

Archive the full conversation to Google Drive, post a summary card to Google Chat (with an **Open Full Google Doc** button), and create a Google Task:

```bash
export GOOGLE_DRIVE_ACCESS_TOKEN="ya29...."
export GOOGLE_DRIVE_FOLDER_ID="your_folder_id"   # optional
export GOOGLE_TASKS_ACCESS_TOKEN="ya29...."
export GOOGLE_CHAT_WEBHOOK_URL="https://chat.googleapis.com/v1/spaces/..."

uv run python -m public_link_enable send "https://share.gemini.google/me3qRX5WK5oo" \
  --drive --chat --task --due 2026-12-31
```

## Run on Demand from GitHub Actions (No Server Required)

Open **Actions → Ingest Public Link (Playwright) → Run workflow** in GitHub, paste any `https://share.gemini.google/...` URL, and run it in `dry_run` mode first or with repository secrets (`GOOGLE_CHAT_WEBHOOK_URL`, `GOOGLE_DRIVE_ACCESS_TOKEN`, `GOOGLE_TASKS_ACCESS_TOKEN`) configured.

## Google Apps Script Companion (`apps_script/Code.gs`)

For static public links and public Google Docs, `apps_script/Code.gs` provides a $0 native Google Workspace option using `UrlFetchApp`, Advanced `Tasks`, and Google Chat webhooks/apps. (Note: Apps Script cannot execute JavaScript for `share.gemini.google` links—use the Python + Playwright bridge or GitHub Actions workflow for those.)
