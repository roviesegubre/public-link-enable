"""public-link-enable package."""

from public_link_enable.google_chat import (
    build_chat_card_payload,
    handle_chat_event,
    send_to_google_chat,
)
from public_link_enable.google_tasks import build_google_task_payload, create_google_task
from public_link_enable.reader import (
    PublicLinkDocument,
    PublicLinkError,
    extract_urls_from_text,
    read_public_link,
)

__version__ = "0.2.0"

__all__ = [
    "PublicLinkDocument",
    "PublicLinkError",
    "__version__",
    "build_chat_card_payload",
    "build_google_task_payload",
    "create_google_task",
    "extract_urls_from_text",
    "handle_chat_event",
    "healthcheck",
    "read_public_link",
    "send_to_google_chat",
]


def healthcheck() -> dict[str, str]:
    """Return basic package status."""
    return {"status": "ok", "version": __version__}
