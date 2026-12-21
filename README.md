# public-link-enable

Capture full multi-turn **Gemini conversations** (including `https://share.gemini.google/...` links), ChatGPT/Claude shares, and long research pages—and send them cleanly into **Google Drive (full Google Doc archive)**, **Google Tasks**, and **Google Chat** with **zero expiring Google OAuth tokens**.

## Recommended Setup (Zero OAuth Secrets, Works on `share.gemini.google`)

Because `share.gemini.google/...` requires a signed-in Google browser session, the cleanest architecture runs capture inside your already-signed-in browser and posts directly to your own **Google Apps Script Web App**:

### Step 1: Deploy the Google Apps Script Web App (`apps_script/Code.gs`)
1. Open [script.google.com](https://script.google.com) → **New project**.
2. Paste `apps_script/Code.gs` into `Code.gs`.
3. In the left sidebar, click **Services (+)** and add **Google Tasks API** (`Tasks`).
4. (Optional) Open **Project Settings → Script Properties** and add:
   - `BRIDGE_SHARED_SECRET` — any random passphrase to protect your Web App URL.
   - `GOOGLE_DRIVE_FOLDER_ID` — target Drive folder ID for archived Google Docs.
   - `GOOGLE_CHAT_WEBHOOK_URL` — Space Incoming Webhook URL if you also want Google Chat cards.
   - `GOOGLE_TASKS_LIST_ID` — defaults to `@default`.
5. Click **Deploy → New deployment → Web app**:
   - **Execute as:** `Me`
   - **Who has access:** `Anyone` (protected by `BRIDGE_SHARED_SECRET`)
6. Copy the deployed `https://script.google.com/macros/s/.../exec` URL.

### Step 2: Capture Any Signed-In Conversation in 1 Click
- **Chrome Extension (recommended on desktop):** Open `chrome://extensions`, enable **Developer mode**, click **Load unpacked**, and select `browser_capture/chrome_extension/`. Open any Gemini chat or `share.gemini.google` link, click the extension, paste your Web App URL once, and click **Capture & Send to Workspace**.
- **1-Click Bookmarklet (desktop or mobile Chrome):** Open `browser_capture/bookmarklet.html` in your browser, paste your Web App URL, and drag **Send to Workspace** to your bookmarks bar (or copy the code into a mobile bookmark).

Each capture automatically:
1. Saves the **full multi-turn conversation** as a native **Google Doc** in your Drive (so other Gemini chats, Gemini Tasks, and NotebookLM can read it natively with no 8 KB truncation).
2. Creates a **Google Task** with the summary, detected action items, original URL, and **Google Doc link**.
3. Posts a **Google Chat Card v2** (when `GOOGLE_CHAT_WEBHOOK_URL` is configured) with **Open Public Link** and **Open Full Google Doc** buttons.

## Python CLI / Webhook Server (Static Links & Automations)

```bash
uv sync --extra browser
uv run ruff check .
uv run ruff format --check .
uv run pytest
node --test tests/test_browser_capture.mjs
```

```bash
uv run public-link-enable read "https://docs.google.com/document/d/<id>/edit" --markdown
uv run public-link-enable send "https://example.com/research" --drive --chat --task --dry-run
```
