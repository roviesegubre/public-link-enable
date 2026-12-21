"""Lightweight HTTP webhook server for Google Chat Apps and public link ingestion."""

from __future__ import annotations

import json
import os
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from public_link_enable.google_chat import handle_chat_event, send_to_google_chat
from public_link_enable.google_drive import archive_to_google_drive_doc
from public_link_enable.google_tasks import create_google_task
from public_link_enable.reader import PublicLinkDocument, PublicLinkError, read_public_link


def create_handler(
    *,
    chat_webhook_url: str | None = None,
    tasks_access_token: str | None = None,
    drive_access_token: str | None = None,
    drive_folder_id: str | None = None,
    tasklist_id: str = "@default",
) -> type[BaseHTTPRequestHandler]:
    """Create an HTTP request handler configured with optional Drive, Chat, and Tasks targets."""

    class PublicLinkRequestHandler(BaseHTTPRequestHandler):
        def _send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=UTF-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                self._send_json(HTTPStatus.OK, {"status": "ok"})
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_POST(self) -> None:  # noqa: N802
            try:
                body = self._read_json_body()
            except json.JSONDecodeError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid JSON: {exc}"})
                return

            if self.path == "/google-chat/events":
                token = (
                    tasks_access_token
                    or os.environ.get("GOOGLE_TASKS_ACCESS_TOKEN")
                    or os.environ.get("GOOGLE_ACCESS_TOKEN", "")
                )

                def _maybe_create_task(doc: PublicLinkDocument) -> dict[str, Any] | None:
                    if not token:
                        return None
                    return create_google_task(token, doc, tasklist_id=tasklist_id)

                response_payload = handle_chat_event(body, on_document=_maybe_create_task)
                self._send_json(HTTPStatus.OK, response_payload)
                return

            if self.path == "/ingest":
                url = str(body.get("url") or "").strip()
                if not url:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing 'url' field"})
                    return
                render_js = str(body.get("render_js") or "auto")
                if render_js not in {"auto", "always", "never"}:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid 'render_js' value"})
                    return
                try:
                    doc = read_public_link(url, render_js=render_js)  # type: ignore[arg-type]
                except PublicLinkError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return

                result: dict[str, Any] = {"document": doc.to_dict()}
                archive_drive = bool(body.get("archive_drive", False))
                send_chat = bool(body.get("send_chat", False))
                create_task = bool(body.get("create_task", False))

                if archive_drive:
                    d_token = (
                        drive_access_token
                        or os.environ.get("GOOGLE_DRIVE_ACCESS_TOKEN")
                        or os.environ.get("GOOGLE_ACCESS_TOKEN", "")
                    )
                    folder = body.get("drive_folder_id") or drive_folder_id
                    result["drive"] = archive_to_google_drive_doc(
                        d_token, doc, folder_id=str(folder) if folder else None
                    )

                if create_task:
                    token = (
                        tasks_access_token
                        or os.environ.get("GOOGLE_TASKS_ACCESS_TOKEN")
                        or os.environ.get("GOOGLE_ACCESS_TOKEN", "")
                    )
                    result["task"] = create_google_task(
                        token,
                        doc,
                        tasklist_id=str(body.get("tasklist_id") or tasklist_id),
                        due=body.get("due"),
                        drive_doc=result.get("drive"),
                    )

                if send_chat:
                    webhook = chat_webhook_url or os.environ.get("GOOGLE_CHAT_WEBHOOK_URL", "")
                    result["chat"] = send_to_google_chat(
                        webhook,
                        doc,
                        task_created=result.get("task"),
                        drive_doc=result.get("drive"),
                    )

                self._send_json(HTTPStatus.OK, result)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    return PublicLinkRequestHandler


def run_server(host: str = "127.0.0.1", port: int = 8080) -> None:
    """Start the HTTP bridge server."""
    handler = create_handler()
    server = ThreadingHTTPServer((host, port), handler)
    try:
        server.serve_forever()
    finally:
        server.server_close()
