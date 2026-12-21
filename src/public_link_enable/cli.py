"""Command-line interface for reading public links and sending them to Google Chat and Tasks."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence

from public_link_enable.google_chat import build_chat_card_payload, send_to_google_chat
from public_link_enable.google_tasks import build_google_task_payload, create_google_task
from public_link_enable.reader import Fetcher, PublicLinkError, read_public_link
from public_link_enable.server import run_server


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="public-link-enable",
        description="Read public share/research links and send them to Google Chat & Google Tasks.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    read_cmd = sub.add_parser("read", help="Fetch and extract structured info from a public link.")
    read_cmd.add_argument("url", help="Public http(s) URL to read.")
    read_cmd.add_argument("--json", action="store_true", help="Output extracted document as JSON.")

    send_cmd = sub.add_parser(
        "send", help="Read a public link and route it to Google Chat and/or Google Tasks."
    )
    send_cmd.add_argument("url", help="Public http(s) URL to read.")
    send_cmd.add_argument("--chat", action="store_true", help="Post card to Google Chat webhook.")
    send_cmd.add_argument("--task", action="store_true", help="Create a Google Task.")
    send_cmd.add_argument(
        "--chat-webhook",
        default=None,
        help="Google Chat Incoming Webhook URL (defaults to GOOGLE_CHAT_WEBHOOK_URL).",
    )
    send_cmd.add_argument(
        "--tasks-token",
        default=None,
        help="Google Tasks OAuth2 access token (defaults to GOOGLE_TASKS_ACCESS_TOKEN).",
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
        help="Print the Google Chat / Google Tasks payloads without sending network requests.",
    )

    serve_cmd = sub.add_parser("serve", help="Run the HTTP webhook bridge server.")
    serve_cmd.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1).")
    serve_cmd.add_argument("--port", type=int, default=8080, help="Bind port (default: 8080).")

    return parser


def main(argv: Sequence[str] | None = None, *, fetcher: Fetcher | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "serve":
        run_server(host=args.host, port=args.port)
        return 0

    try:
        doc = read_public_link(args.url, fetcher=fetcher)
    except PublicLinkError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.command == "read":
        if args.json:
            print(json.dumps(doc.to_dict(), indent=2))
        else:
            print(f"Title: {doc.title}")
            print(f"Type:  {doc.source_type}")
            print(f"URL:   {doc.url}")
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
        send_chat = args.chat or (not args.chat and not args.task)
        send_task = args.task or (not args.chat and not args.task)
        output: dict[str, object] = {"document": doc.to_dict()}

        if args.dry_run:
            if send_task:
                output["google_task_payload"] = build_google_task_payload(doc, due=args.due)
            if send_chat:
                output["google_chat_payload"] = build_chat_card_payload(doc)
            print(json.dumps(output, indent=2))
            return 0

        try:
            task_result = None
            if send_task:
                token = args.tasks_token or os.environ.get("GOOGLE_TASKS_ACCESS_TOKEN", "")
                task_result = create_google_task(
                    token, doc, tasklist_id=args.tasklist, due=args.due
                )
                output["google_task_response"] = task_result
            if send_chat:
                webhook = args.chat_webhook or os.environ.get("GOOGLE_CHAT_WEBHOOK_URL", "")
                output["google_chat_response"] = send_to_google_chat(
                    webhook, doc, task_created=task_result
                )
        except PublicLinkError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

        print(json.dumps(output, indent=2))
        return 0

    return 0
