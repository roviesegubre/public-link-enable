"""Google Chat Card v2 formatting, Incoming Webhook sender, and Chat App event handler."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from public_link_enable.reader import (
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_USER_AGENT,
    Fetcher,
    PublicLinkDocument,
    PublicLinkError,
    extract_urls_from_text,
    read_public_link,
)

JSONPoster = Callable[[str, dict[str, Any], dict[str, str], int], dict[str, Any]]


def default_json_poster(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """POST a JSON payload using stdlib urllib and return parsed JSON."""
    data = json.dumps(payload).encode("utf-8")
    merged_headers = {
        "Content-Type": "application/json; charset=UTF-8",
        "User-Agent": DEFAULT_USER_AGENT,
        **headers,
    }
    request = Request(url, data=data, headers=merged_headers, method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip() else {"status": "ok"}
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise PublicLinkError(f"HTTP {exc.code} from {url}: {detail[:300]}") from exc
    except URLError as exc:
        raise PublicLinkError(f"Network error posting to {url}: {exc.reason}") from exc


def build_chat_card_payload(
    doc: PublicLinkDocument,
    *,
    task_created: dict[str, Any] | None = None,
    drive_doc: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a Google Chat Card v2 payload for a public link document."""
    widgets: list[dict[str, Any]] = []

    if doc.excerpt:
        widgets.append({"textParagraph": {"text": doc.excerpt}})

    if doc.action_items:
        bullet_lines = "\n".join(f"• {item}" for item in doc.action_items[:5])
        widgets.append(
            {
                "decoratedText": {
                    "topLabel": "Detected Action Items",
                    "text": bullet_lines,
                    "wrapText": True,
                }
            }
        )

    if doc.warning:
        widgets.append(
            {
                "decoratedText": {
                    "topLabel": "Note",
                    "text": doc.warning,
                    "wrapText": True,
                }
            }
        )

    if task_created and task_created.get("title"):
        widgets.append(
            {
                "decoratedText": {
                    "topLabel": "Google Task Created",
                    "text": str(task_created["title"]),
                    "wrapText": True,
                }
            }
        )

    buttons: list[dict[str, Any]] = [
        {
            "text": "Open Public Link",
            "onClick": {"openLink": {"url": doc.url}},
        }
    ]
    if drive_doc and drive_doc.get("webViewLink"):
        buttons.append(
            {
                "text": "Open Full Google Doc",
                "onClick": {"openLink": {"url": str(drive_doc["webViewLink"])}},
            }
        )

    widgets.append({"buttonList": {"buttons": buttons}})

    subtitle = doc.source_type.replace("_", " ").title()
    return {
        "text": f"{doc.title} — {doc.url}",
        "cardsV2": [
            {
                "cardId": "public-link-card",
                "card": {
                    "header": {
                        "title": doc.title[:200],
                        "subtitle": subtitle,
                    },
                    "sections": [{"widgets": widgets}],
                },
            }
        ],
    }


def send_to_google_chat(
    webhook_url: str,
    doc: PublicLinkDocument,
    *,
    task_created: dict[str, Any] | None = None,
    drive_doc: dict[str, Any] | None = None,
    poster: JSONPoster | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Send a formatted public link card to a Google Chat Incoming Webhook."""
    if not webhook_url.startswith("https://chat.googleapis.com/"):
        raise PublicLinkError(
            "Google Chat webhook URL must start with https://chat.googleapis.com/"
        )
    payload = build_chat_card_payload(doc, task_created=task_created, drive_doc=drive_doc)
    active_poster = poster or default_json_poster
    return active_poster(webhook_url, payload, {}, timeout)


def handle_chat_event(
    event: dict[str, Any],
    *,
    fetcher: Fetcher | None = None,
    browser_fetcher: Fetcher | None = None,
    on_document: Callable[[PublicLinkDocument], dict[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """Handle an incoming Google Chat App event by reading the first public link in the message."""
    message = event.get("message") or {}
    text = str(message.get("argumentText") or message.get("text") or "").strip()
    urls = extract_urls_from_text(text)
    if not urls:
        return {
            "text": (
                "Paste a public link (such as a shared Gemini chat, Google Doc, or research "
                "article) and I will read it and summarize it here."
            )
        }

    try:
        doc = read_public_link(urls[0], fetcher=fetcher, browser_fetcher=browser_fetcher)
    except PublicLinkError as exc:
        return {"text": f"Could not read public link: {exc}"}

    task_result = on_document(doc) if on_document else None
    return build_chat_card_payload(doc, task_created=task_result)
