from typing import Any

from public_link_enable.google_chat import build_chat_card_payload
from public_link_enable.google_drive import archive_to_google_drive_doc, build_drive_doc_multipart
from public_link_enable.google_tasks import build_google_task_payload
from public_link_enable.reader import FetchedResponse, classify_source_type, read_public_link

GEMINI_SPA_SHELL = """
<html>
  <head>
    <meta property="og:title" content="\u200eGemini - direct access to Google AI" />
    <meta property="og:description" content="Created with Gemini" />
  </head>
  <body><script>window.WIZ_global_data = {"app":"BardChatUi"};</script></body>
</html>
"""

GEMINI_RENDERED_HTML = """
<html>
  <head>
    <title>Gemini</title>
    <meta property="og:title" content="\u200eGemini - direct access to Google AI" />
    <meta property="og:description" content="Created with Gemini" />
  </head>
  <body>
    <main>
      <h1>Battery Storage Research Comparison</h1>
      <share-turn-viewer>
        <user-query><p>Compare LFP vs sodium-ion grid storage for 2026.</p></user-query>
        <model-response>
          <p>LFP dominates utility deployments while sodium-ion targets cold climates.</p>
          <p>TODO: Verify 2026 pack pricing from BNEF</p>
        </model-response>
      </share-turn-viewer>
    </main>
  </body>
</html>
"""


def test_share_gemini_google_classified_as_gemini_share() -> None:
    assert classify_source_type("https://share.gemini.google/me3qRX5WK5oo") == "gemini_share"


def test_gemini_share_uses_browser_fetcher_and_extracts_turns() -> None:
    called: list[str] = []

    def fake_browser(url: str, timeout: int) -> FetchedResponse:
        called.append(url)
        return FetchedResponse(
            final_url="https://gemini.google.com/share/8bd72be1dc57",
            status_code=200,
            content_type="text/html; charset=utf-8",
            body=GEMINI_RENDERED_HTML,
        )

    doc = read_public_link(
        "https://share.gemini.google/me3qRX5WK5oo",
        browser_fetcher=fake_browser,
        render_js="auto",
    )
    assert called == ["https://share.gemini.google/me3qRX5WK5oo"]
    assert doc.rendered_with_browser is True
    assert doc.readable is True
    assert doc.title == "Battery Storage Research Comparison"
    assert "### User" in doc.content
    assert "### Gemini" in doc.content
    assert "Compare LFP vs sodium-ion grid storage for 2026." in doc.content
    assert doc.action_items == ["Verify 2026 pack pricing from BNEF"]
    md = doc.to_markdown()
    assert "# Battery Storage Research Comparison" in md
    assert "- [ ] Verify 2026 pack pricing from BNEF" in md


def test_auto_mode_falls_back_to_browser_when_http_returns_spa_shell() -> None:
    calls: list[str] = []

    def fake_http(url: str, timeout: int) -> FetchedResponse:
        calls.append("http")
        return FetchedResponse(
            final_url=url,
            status_code=200,
            content_type="text/html",
            body=GEMINI_SPA_SHELL,
        )

    def fake_browser(url: str, timeout: int) -> FetchedResponse:
        calls.append("browser")
        return FetchedResponse(
            final_url=url,
            status_code=200,
            content_type="text/html",
            body=GEMINI_RENDERED_HTML,
        )

    doc = read_public_link(
        "https://example.com/spa-share",
        fetcher=fake_http,
        browser_fetcher=fake_browser,
        render_js="auto",
    )
    assert calls == ["http", "browser"]
    assert doc.rendered_with_browser is True
    assert doc.readable is True


def test_drive_archiver_and_chat_task_links() -> None:
    def fake_browser(url: str, timeout: int) -> FetchedResponse:
        return FetchedResponse(
            final_url=url,
            status_code=200,
            content_type="text/html",
            body=GEMINI_RENDERED_HTML,
        )

    doc = read_public_link(
        "https://share.gemini.google/me3qRX5WK5oo",
        browser_fetcher=fake_browser,
    )

    body, content_type = build_drive_doc_multipart(doc, folder_id="folder_123", boundary="testb")
    assert content_type == "multipart/related; boundary=testb"
    decoded = body.decode("utf-8")
    assert '"mimeType": "application/vnd.google-apps.document"' in decoded
    assert '"parents": ["folder_123"]' in decoded
    assert "### Gemini" in decoded

    captured: dict[str, Any] = {}

    def fake_raw_poster(
        url: str, raw_body: bytes, headers: dict[str, str], timeout: int
    ) -> dict[str, Any]:
        captured["url"] = url
        captured["headers"] = headers
        return {
            "id": "doc_999",
            "name": doc.title,
            "webViewLink": "https://docs.google.com/document/d/doc_999/edit",
        }

    drive_doc = archive_to_google_drive_doc(
        "drive-token", doc, folder_id="folder_123", poster=fake_raw_poster
    )
    assert drive_doc["id"] == "doc_999"
    assert captured["headers"]["Authorization"] == "Bearer drive-token"

    task_payload = build_google_task_payload(doc, drive_doc=drive_doc)
    assert "https://docs.google.com/document/d/doc_999/edit" in task_payload["notes"]

    card_payload = build_chat_card_payload(doc, drive_doc=drive_doc)
    widgets = card_payload["cardsV2"][0]["card"]["sections"][0]["widgets"]
    buttons = widgets[-1]["buttonList"]["buttons"]
    assert any(b["text"] == "Open Full Google Doc" for b in buttons)
