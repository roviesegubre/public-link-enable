"""Google Tasks API v1 payload formatting and task creation client."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from public_link_enable.google_chat import JSONPoster, default_json_poster
from public_link_enable.reader import (
    DEFAULT_TIMEOUT_SECONDS,
    PublicLinkDocument,
    PublicLinkError,
)

GOOGLE_TASKS_API_BASE = "https://tasks.googleapis.com/tasks/v1"


def build_google_task_payload(
    doc: PublicLinkDocument,
    *,
    due: str | None = None,
    drive_doc: dict[str, Any] | None = None,
    max_notes_chars: int = 8000,
) -> dict[str, Any]:
    """Build a Google Tasks API v1 Task resource from a PublicLinkDocument."""
    lines = [
        f"Source: {doc.url}",
        f"Type: {doc.source_type}",
    ]
    if drive_doc and drive_doc.get("webViewLink"):
        lines.append(f"Full Archive (Google Doc): {drive_doc['webViewLink']}")
    if doc.excerpt:
        lines.extend(["", "Summary:", doc.excerpt])
    if doc.action_items:
        lines.append("")
        lines.append("Action Items:")
        lines.extend(f"- {item}" for item in doc.action_items)
    if doc.warning:
        lines.extend(["", f"Note: {doc.warning}"])

    notes = "\n".join(lines)[:max_notes_chars]
    payload: dict[str, Any] = {
        "title": doc.title[:1024],
        "notes": notes,
    }
    if due:
        # Google Tasks expects RFC 3339 timestamp (e.g. 2026-12-25T00:00:00.000Z)
        normalized_due = f"{due}T00:00:00.000Z" if len(due) == 10 else due
        payload["due"] = normalized_due
    return payload


def create_google_task(
    access_token: str,
    doc: PublicLinkDocument,
    *,
    tasklist_id: str = "@default",
    due: str | None = None,
    drive_doc: dict[str, Any] | None = None,
    poster: JSONPoster | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Create a Google Task in the given tasklist using an OAuth2 access token."""
    token = access_token.strip()
    if not token:
        raise PublicLinkError("A Google Tasks OAuth access token is required.")

    encoded_list = quote(tasklist_id, safe="@")
    endpoint = f"{GOOGLE_TASKS_API_BASE}/lists/{encoded_list}/tasks"
    payload = build_google_task_payload(doc, due=due, drive_doc=drive_doc)
    headers = {"Authorization": f"Bearer {token}"}
    active_poster = poster or default_json_poster
    return active_poster(endpoint, payload, headers, timeout)
