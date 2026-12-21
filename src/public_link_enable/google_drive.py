"""Google Drive full-text Google Doc archiver for long conversations and research links."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from public_link_enable.reader import (
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_USER_AGENT,
    PublicLinkDocument,
    PublicLinkError,
)

GOOGLE_DRIVE_UPLOAD_URL = (
    "https://www.googleapis.com/upload/drive/v3/files"
    "?uploadType=multipart&fields=id,name,webViewLink"
)

RawPoster = Callable[[str, bytes, dict[str, str], int], dict[str, Any]]


def default_raw_poster(
    url: str,
    body: bytes,
    headers: dict[str, str],
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """POST raw bytes (multipart/related) and parse the JSON response."""
    merged_headers = {"User-Agent": DEFAULT_USER_AGENT, **headers}
    request = Request(url, data=body, headers=merged_headers, method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip() else {"status": "ok"}
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise PublicLinkError(f"HTTP {exc.code} from Google Drive API: {detail[:300]}") from exc
    except URLError as exc:
        raise PublicLinkError(f"Network error calling Google Drive API: {exc.reason}") from exc


def build_drive_doc_multipart(
    doc: PublicLinkDocument,
    *,
    folder_id: str | None = None,
    boundary: str | None = None,
) -> tuple[bytes, str]:
    """Build a multipart/related payload creating a native Google Doc from extracted text."""
    actual_boundary = boundary or f"public_link_enable_{uuid.uuid4().hex}"
    metadata: dict[str, Any] = {
        "name": doc.title[:200],
        "mimeType": "application/vnd.google-apps.document",
    }
    if folder_id:
        metadata["parents"] = [folder_id]

    full_body = doc.to_markdown()
    parts = [
        f"--{actual_boundary}\r\n"
        "Content-Type: application/json; charset=UTF-8\r\n\r\n"
        f"{json.dumps(metadata)}\r\n",
        f"--{actual_boundary}\r\nContent-Type: text/markdown; charset=UTF-8\r\n\r\n{full_body}\r\n",
        f"--{actual_boundary}--\r\n",
    ]
    payload = "".join(parts).encode("utf-8")
    content_type = f"multipart/related; boundary={actual_boundary}"
    return payload, content_type


def archive_to_google_drive_doc(
    access_token: str,
    doc: PublicLinkDocument,
    *,
    folder_id: str | None = None,
    poster: RawPoster | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Archive a full PublicLinkDocument into Google Drive as a native Google Doc."""
    token = access_token.strip()
    if not token:
        raise PublicLinkError("A Google Drive OAuth access token is required.")

    body, content_type = build_drive_doc_multipart(doc, folder_id=folder_id)
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": content_type,
    }
    active_poster = poster or default_raw_poster
    return active_poster(GOOGLE_DRIVE_UPLOAD_URL, body, headers, timeout)
