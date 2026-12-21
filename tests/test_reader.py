import pytest

from public_link_enable.reader import (
    FetchedResponse,
    PublicLinkError,
    classify_source_type,
    extract_urls_from_text,
    normalize_fetch_url,
    read_public_link,
    validate_public_url,
)


def test_extract_urls_from_text_trims_punctuation_and_deduplicates() -> None:
    text = (
        "Check this share https://gemini.google.com/share/abc123, "
        "and also (https://docs.google.com/document/d/doc_99/edit?usp=sharing)! "
        "Duplicate: https://gemini.google.com/share/abc123."
    )
    assert extract_urls_from_text(text) == [
        "https://gemini.google.com/share/abc123",
        "https://docs.google.com/document/d/doc_99/edit?usp=sharing",
    ]


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://gemini.google.com/share/xyz", "gemini_share"),
        ("https://g.co/gemini/share/xyz", "gemini_share"),
        ("https://chatgpt.com/share/123", "chatgpt_share"),
        ("https://claude.ai/share/456", "claude_share"),
        ("https://docs.google.com/document/d/abc123/edit", "google_doc"),
        ("https://github.com/roviesegubre/public-link-enable", "github"),
        ("https://arxiv.org/abs/2501.00001", "research_paper"),
        ("https://example.com/blog/post", "web_article"),
    ],
)
def test_classify_source_type(url: str, expected: str) -> None:
    assert classify_source_type(url) == expected


def test_normalize_fetch_url_rewrites_google_doc() -> None:
    url = "https://docs.google.com/document/d/1AbC_dEf-123/edit?usp=sharing"
    assert normalize_fetch_url(url) == (
        "https://docs.google.com/document/d/1AbC_dEf-123/export?format=txt"
    )


@pytest.mark.parametrize(
    "bad_url",
    [
        "file:///etc/passwd",
        "ftp://example.com/file",
        "http://localhost:8080/secret",
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
    ],
)
def test_validate_public_url_rejects_non_public_targets(bad_url: str) -> None:
    with pytest.raises(PublicLinkError):
        validate_public_url(bad_url)


def test_read_public_link_extracts_html_metadata_and_action_items() -> None:
    html = """
    <html>
      <head>
        <title>Fallback Title</title>
        <meta property="og:title" content="Deep Research: Battery Storage 2026" />
        <meta
          property="og:description"
          content="Comparison of grid-scale LFP and sodium-ion costs."
        />
        <style>.hidden { display: none; }</style>
      </head>
      <body>
        <nav>Menu Home About</nav>
        <article>
          <h1>Deep Research: Battery Storage 2026</h1>
          <p>LFP pack prices dropped significantly across utility deployments.</p>
          <p>- [ ] Compare regional interconnection queues</p>
          <p>TODO: Share findings with engineering team</p>
        </article>
        <script>console.log("ignore me")</script>
      </body>
    </html>
    """

    def fake_fetcher(url: str, timeout: int) -> FetchedResponse:
        return FetchedResponse(
            final_url=url,
            status_code=200,
            content_type="text/html; charset=utf-8",
            body=html,
        )

    doc = read_public_link("https://example.com/research/battery", fetcher=fake_fetcher)
    assert doc.readable is True
    assert doc.warning is None
    assert doc.title == "Deep Research: Battery Storage 2026"
    assert "Comparison of grid-scale LFP" in doc.excerpt
    assert "ignore me" not in doc.content
    assert "Menu Home About" not in doc.content
    assert doc.action_items == [
        "Compare regional interconnection queues",
        "Share findings with engineering team",
    ]


def test_read_public_link_flags_js_or_auth_wall() -> None:
    def fake_fetcher(url: str, timeout: int) -> FetchedResponse:
        return FetchedResponse(
            final_url=url,
            status_code=200,
            content_type="text/html",
            body=(
                "<html><head><title>Shared Chat</title></head>"
                "<body>Sign in to continue</body></html>"
            ),
        )

    doc = read_public_link("https://gemini.google.com/share/abc", fetcher=fake_fetcher)
    assert doc.readable is False
    assert doc.warning is not None
    assert doc.title == "Shared Chat"
    assert doc.source_type == "gemini_share"
