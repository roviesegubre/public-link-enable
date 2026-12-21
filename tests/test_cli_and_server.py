import json
from http.server import ThreadingHTTPServer
from threading import Thread
from urllib.request import Request, urlopen

from public_link_enable.cli import main
from public_link_enable.reader import FetchedResponse
from public_link_enable.server import create_handler


def _fake_fetcher(url: str, timeout: int) -> FetchedResponse:
    return FetchedResponse(
        final_url=url,
        status_code=200,
        content_type="text/html",
        body=(
            "<html><head><title>Shared Research</title></head>"
            "<body><p>Summary body text.</p></body></html>"
        ),
    )


def test_cli_read_json(capsys) -> None:
    exit_code = main(["read", "https://example.com/share/1", "--json"], fetcher=_fake_fetcher)
    assert exit_code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["title"] == "Shared Research"
    assert data["url"] == "https://example.com/share/1"


def test_cli_send_dry_run(capsys) -> None:
    exit_code = main(
        ["send", "https://example.com/share/1", "--dry-run", "--due", "2026-12-25"],
        fetcher=_fake_fetcher,
    )
    assert exit_code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["google_task_payload"]["due"] == "2026-12-25T00:00:00.000Z"
    assert data["google_chat_payload"]["cardsV2"][0]["card"]["header"]["title"] == "Shared Research"


def test_server_health_and_chat_event_without_link() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), create_handler())
    port = server.server_address[1]
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as resp:
            assert resp.status == 200
            assert json.loads(resp.read().decode("utf-8")) == {"status": "ok"}

        req = Request(
            f"http://127.0.0.1:{port}/google-chat/events",
            data=json.dumps({"message": {"text": "hello without links"}}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req, timeout=5) as resp:
            assert resp.status == 200
            body = json.loads(resp.read().decode("utf-8"))
            assert "Paste a public link" in body["text"]
    finally:
        server.shutdown()
        server.server_close()
