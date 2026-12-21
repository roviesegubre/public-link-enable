from typing import Any

import pytest

from public_link_enable.google_chat import (
    build_chat_card_payload,
    handle_chat_event,
    send_to_google_chat,
)
from public_link_enable.google_tasks import build_google_task_payload, create_google_task
from public_link_enable.reader import FetchedResponse, PublicLinkDocument, PublicLinkError


def _sample_doc() -> PublicLinkDocument:
    return PublicLinkDocument(
        url="https://gemini.google.com/share/research-123",
        fetch_url="https://gemini.google.com/share/research-123",
        source_type="gemini_share",
        title="Q4 Product Research Notes",
        description="Summary of top customer requests.",
        excerpt="Summary of top customer requests.",
        content="Summary of top customer requests.\nTODO: Draft RFC",
        action_items=["Draft RFC"],
    )


def test_build_chat_card_payload_includes_button_and_actions() -> None:
    payload = build_chat_card_payload(
        _sample_doc(), task_created={"title": "Q4 Product Research Notes"}
    )
    assert payload["cardsV2"][0]["card"]["header"]["title"] == "Q4 Product Research Notes"
    widgets = payload["cardsV2"][0]["card"]["sections"][0]["widgets"]
    assert any("buttonList" in w for w in widgets)
    assert any(
        w.get("decoratedText", {}).get("topLabel") == "Detected Action Items" for w in widgets
    )
    assert any(w.get("decoratedText", {}).get("topLabel") == "Google Task Created" for w in widgets)


def test_send_to_google_chat_validates_webhook_and_posts() -> None:
    captured: dict[str, Any] = {}

    def fake_poster(
        url: str, payload: dict[str, Any], headers: dict[str, str], timeout: int
    ) -> dict[str, Any]:
        captured["url"] = url
        captured["payload"] = payload
        return {"name": "spaces/AAA/messages/111"}

    with pytest.raises(PublicLinkError):
        send_to_google_chat("https://evil.example.com/hook", _sample_doc(), poster=fake_poster)

    webhook = "https://chat.googleapis.com/v1/spaces/AAA/messages?key=k&token=t"
    resp = send_to_google_chat(webhook, _sample_doc(), poster=fake_poster)
    assert resp["name"] == "spaces/AAA/messages/111"
    assert captured["url"] == webhook


def test_handle_chat_event_reads_link_and_runs_task_callback() -> None:
    def fake_fetcher(url: str, timeout: int) -> FetchedResponse:
        return FetchedResponse(
            final_url=url,
            status_code=200,
            content_type="text/plain",
            body="Research Brief\nKey takeaway from shared doc.\nTODO: Review numbers",
        )

    created_titles: list[str] = []

    def fake_on_doc(doc: PublicLinkDocument) -> dict[str, Any]:
        created_titles.append(doc.title)
        return {"id": "task-1", "title": doc.title}

    event = {
        "message": {
            "text": "Please save https://docs.google.com/document/d/doc42/edit for tomorrow"
        }
    }
    reply = handle_chat_event(event, fetcher=fake_fetcher, on_document=fake_on_doc)
    assert created_titles == ["Research Brief"]
    assert reply["cardsV2"][0]["card"]["header"]["title"] == "Research Brief"


def test_build_and_create_google_task() -> None:
    payload = build_google_task_payload(_sample_doc(), due="2026-12-31")
    assert payload["title"] == "Q4 Product Research Notes"
    assert payload["due"] == "2026-12-31T00:00:00.000Z"
    assert "https://gemini.google.com/share/research-123" in payload["notes"]
    assert "- Draft RFC" in payload["notes"]

    captured: dict[str, Any] = {}

    def fake_poster(
        url: str, body: dict[str, Any], headers: dict[str, str], timeout: int
    ) -> dict[str, Any]:
        captured["url"] = url
        captured["body"] = body
        captured["headers"] = headers
        return {"id": "tsk_123", "title": body["title"]}

    result = create_google_task("test-token", _sample_doc(), due="2026-12-31", poster=fake_poster)
    assert result["id"] == "tsk_123"
    assert captured["url"] == "https://tasks.googleapis.com/tasks/v1/lists/@default/tasks"
    assert captured["headers"]["Authorization"] == "Bearer test-token"
