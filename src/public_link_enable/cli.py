"""Command-line interface for reading public links and sending them to Drive, Chat, and Tasks."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence

from public_link_enable.google_chat import build_chat_card_payload, send_to_google_chat
from public_link_enable.google_drive import archive_to_google_drive_doc
from public_link_enable.google_tasks import build_google_task_payload, create_google_task
from public_link_enable.reader import Fetcher, PublicLinkError, read_public_link
from public_link_enable.server import run_server


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="public-link-enable",
        description=(
            "Read public share/research links (including JS-rendered Gemini shares) "
            "and route them to Google Drive, Google Chat, and Google Tasks."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    read_cmd = sub.add_parser("read", help="Fetch and extract structured info from a public link.")
    read_cmd.add_argument("url", help="Public http(s) URL to read.")
    read_cmd.add_argument(
        "--render-js",
        choices=("auto", "always", "never"),
        default="auto",
        help="JavaScript rendering mode via Playwright (default: auto).",
    )
    read_cmd.add_argument("--json", action="store_true", help="Output extracted document as JSON.")
    read_cmd.add_argument(
        "--markdown",
        action="store_true",
        help="Output full extracted content as clean Markdown.",
    )

    send_cmd = sub.add_parser(
        "send",
        help="Read a public link and route it to Google Drive, Google Chat, and/or Google Tasks.",
    )
    send_cmd.add_argument("url", help="Public http(s) URL to read.")
    send_cmd.add_argument(
        "--render-js",
        choices=("auto", "always", "never"),
        default="auto",
        help="JavaScript rendering mode via Playwright (default: auto).",
    )
    send_cmd.add_argument(
        "--drive",
        action="store_true",
        help="Archive the full transcript/article into a native Google Doc in Drive.",
    )
    send_cmd.add_argument("--chat", action="store_true", help="Post card to Google Chat webhook.")
    send_cmd.add_argument("--task", action="store_true", help="Create a Google Task.")
    send_cmd.add_argument(
        "--drive-folder",
        default=None,
        help="Optional Google Drive folder ID (defaults to GOOGLE_DRIVE_FOLDER_ID).",
    )
    send_cmd.add_argument(
        "--drive-token",
        default=None,
        help=(
            "Google Drive OAuth2 token "
            "(defaults to GOOGLE_DRIVE_ACCESS_TOKEN or GOOGLE_ACCESS_TOKEN)."
        ),
    )
    send_cmd.add_argument(
        "--chat-webhook",
        default=None,
        help="Google Chat Incoming Webhook URL (defaults to GOOGLE_CHAT_WEBHOOK_URL).",
    )
    send_cmd.add_argument(
        "--tasks-token",
        default=None,
        help=(
            "Google Tasks OAuth2 token "
            "(defaults to GOOGLE_TASKS_ACCESS_TOKEN or GOOGLE_ACCESS_TOKEN)."
        ),
    )
    send_cmd.add_argument(
        "--tasklist",
        default="@default",
        help="Google Tasks list ID (default: @default).",
    )
    send_cmd.add_argument(
        "--due",
        default=None,
        help="Optional due date in YYYY-MM-DD or RFC 3339 format.",
    )
    send_cmd.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the Google Drive / Chat / Tasks payloads without sending network requests.",
    )

    serve_cmd = sub.add_parser("serve", help="Run the HTTP webhook bridge server.")
    serve_cmd.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1).")
    serve_cmd.add_argument("--port", type=int, default=8080, help="Bind port (default: 8080).")

    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    fetcher: Fetcher | None = None,
    browser_fetcher: Fetcher | None = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "serve":
        run_server(host=args.host, port=args.port)
        return 0

    try:
        doc = read_public_link(
            args.url,
            fetcher=fetcher,
            browser_fetcher=browser_fetcher,
            render_js=args.render_js,
        )
    except PublicLinkError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.command == "read":
        if args.json:
            print(json.dumps(doc.to_dict(), indent=2))
        elif args.markdown:
            print(doc.to_markdown(), end="")
        else:
            print(f"Title:   {doc.title}")
            print(f"Type:    {doc.source_type}")
            print(f"URL:     {doc.url}")
            print(f"Browser: {'yes' if doc.rendered_with_browser else 'no'}")
            if doc.excerpt:
                print(f"\nSummary:\n{doc.excerpt}")
            if doc.action_items:
                print("\nAction Items:")
                for item in doc.action_items:
                    print(f"- {item}")
            if doc.warning:
                print(f"\nWarning: {doc.warning}")
        return 0

    if args.command == "send":
        any_target = args.drive or args.chat or args.task
        send_drive = args.drive
        send_chat = args.chat or not any_target
        send_task = args.task or not any_target
        output: dict[str, object] = {"document": doc.to_dict()}

        if args.dry_run:
            fake_drive = (
                {"name": doc.title, "webViewLink": "https://docs.google.com/document/d/DRY_RUN"}
                if send_drive
                else None
            )
            if send_drive:
                output["google_drive_markdown"] = doc.to_markdown()
            if send_task:
                output["google_task_payload"] = build_google_task_payload(
                    doc, due=args.due, drive_doc=fake_drive
                )
            if send_chat:
                output["google_chat_payload"] = build_chat_card_payload(doc, drive_doc=fake_drive)
            print(json.dumps(output, indent=2))
            return 0

        try:
            drive_result = None
            if send_drive:
                drive_token = (
                    args.drive_token
                    or os.environ.get("GOOGLE_DRIVE_ACCESS_TOKEN")
                    or os.environ.get("GOOGLE_ACCESS_TOKEN", "")
                )
                folder_id = args.drive_folder or os.environ.get("GOOGLE_DRIVE_FOLDER_ID")
                drive_result = archive_to_google_drive_doc(drive_token, doc, folder_id=folder_id)
                output["google_drive_response"] = drive_result

            task_result = None
            if send_task:
                token = (
                    args.tasks_token
                    or os.environ.get("GOOGLE_TASKS_ACCESS_TOKEN")
                    or os.environ.get("GOOGLE_ACCESS_TOKEN", "")
                )
                task_result = create_google_task(
                    token,
                    doc,
                    tasklist_id=args.tasklist,
                    due=args.due,
                    drive_doc=drive_result,
                )
                output["google_task_response"] = task_result

            if send_chat:
                webhook = args.chat_webhook or os.environ.get("GOOGLE_CHAT_WEBHOOK_URL", "")
                output["google_chat_response"] = send_to_google_chat(
                    webhook,
                    doc,
                    task_created=task_result,
                    drive_doc=drive_result,
                )
        except PublicLinkError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

        print(json.dumps(output, indent=2))
        return 0

    return 0
