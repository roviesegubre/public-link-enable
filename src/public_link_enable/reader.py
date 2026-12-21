"""Public link validation, fetching, JS-rendering fallback, and content extraction."""

from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

DEFAULT_USER_AGENT = "public-link-enable/0.3 (+https://github.com/roviesegubre/public-link-enable)"
DEFAULT_TIMEOUT_SECONDS = 20
MAX_RESPONSE_BYTES = 4 * 1024 * 1024  # 4 MiB

RenderJSMode = Literal["auto", "always", "never"]

_URL_REGEX = re.compile(r"https?://[^\s<>()\"']+")
_GOOGLE_DOC_ID_REGEX = re.compile(r"/document/d/([a-zA-Z0-9_-]+)")
_ACTION_LINE_REGEX = re.compile(
    r"^\s*(?:[-*•]\s*\[[ ]\]|\[\s*\]|TODO:|ACTION:|NEXT STEP:)\s*(.+)$",
    re.IGNORECASE,
)

_AUTH_WALL_MARKERS = (
    "sign in to continue",
    "sign in to view",
    "log in to continue",
    "enable javascript to run this app",
    "you need to enable javascript",
    "access denied",
)

_GENERIC_SHELL_TITLES = frozenset(
    {
        "gemini - direct access to google ai",
        "gemini",
        "chatgpt",
        "claude",
    }
)


class PublicLinkError(ValueError):
    """Raised when a URL is invalid, unsafe, or cannot be fetched."""


@dataclass(slots=True)
class FetchedResponse:
    """Raw HTTP or browser-rendered response returned by a fetcher."""

    final_url: str
    status_code: int
    content_type: str
    body: str


@dataclass(slots=True)
class PublicLinkDocument:
    """Structured content extracted from a public share or research URL."""

    url: str
    fetch_url: str
    source_type: str
    title: str
    description: str = ""
    excerpt: str = ""
    content: str = ""
    action_items: list[str] = field(default_factory=list)
    readable: bool = True
    warning: str | None = None
    rendered_with_browser: bool = False

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    def to_markdown(self) -> str:
        """Format the full extracted document as clean Markdown for Drive archiving or sharing."""
        lines = [
            f"# {self.title}",
            "",
            f"- **Source URL:** {self.url}",
            f"- **Source Type:** {self.source_type}",
            f"- **Rendered with Browser:** {'Yes' if self.rendered_with_browser else 'No'}",
        ]
        if self.warning:
            lines.append(f"- **Warning:** {self.warning}")
        if self.description:
            lines.extend(["", "## Summary", "", self.description])
        if self.action_items:
            lines.extend(["", "## Action Items", ""])
            lines.extend(f"- [ ] {item}" for item in self.action_items)
        if self.content:
            lines.extend(["", "## Full Content", "", self.content])
        return "\n".join(lines).strip() + "\n"


Fetcher = Callable[[str, int], FetchedResponse]


class _HTMLContentExtractor(HTMLParser):
    """Lightweight stdlib HTML parser that extracts metadata, chat turns, and readable text."""

    _SKIP_TAGS = frozenset({"script", "style", "noscript", "svg", "nav", "footer", "iframe"})
    _BLOCK_TAGS = frozenset(
        {"p", "div", "section", "article", "li", "br", "h1", "h2", "h3", "h4", "tr", "pre"}
    )
    _USER_TURN_TAGS = frozenset({"user-query"})
    _MODEL_TURN_TAGS = frozenset({"model-response"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self._in_h1 = False
        self._active_role: str | None = None
        self._active_turn_chunks: list[str] = []
        self.turns: list[tuple[str, str]] = []
        self.title_parts: list[str] = []
        self.h1_parts: list[str] = []
        self.meta: dict[str, str] = {}
        self.text_chunks: list[str] = []
        self.paragraph_count = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        if lower in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if lower == "p":
            self.paragraph_count += 1
        if lower == "title":
            self._in_title = True
        elif lower == "h1" and not self.h1_parts:
            self._in_h1 = True
        elif lower == "meta":
            attr_map = {k.lower(): (v or "").strip() for k, v in attrs}
            key = attr_map.get("property") or attr_map.get("name") or ""
            content = attr_map.get("content", "")
            if key and content:
                self.meta[key.lower()] = content
        elif lower in self._USER_TURN_TAGS:
            self._active_role = "User"
            self._active_turn_chunks = []
        elif lower in self._MODEL_TURN_TAGS:
            self._active_role = "Gemini"
            self._active_turn_chunks = []
        elif lower in self._BLOCK_TAGS:
            self.text_chunks.append("\n")
            if self._active_role is not None:
                self._active_turn_chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in self._SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if lower == "title":
            self._in_title = False
        elif lower == "h1":
            self._in_h1 = False
        elif lower in self._USER_TURN_TAGS or lower in self._MODEL_TURN_TAGS:
            if self._active_role is not None:
                turn_text = _collapse_lines("".join(self._active_turn_chunks))
                if turn_text:
                    self.turns.append((self._active_role, turn_text))
                self._active_role = None
                self._active_turn_chunks = []
        elif lower in self._BLOCK_TAGS and self._skip_depth == 0:
            self.text_chunks.append("\n")
            if self._active_role is not None:
                self._active_turn_chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            self.title_parts.append(data)
            return
        if self._in_h1:
            self.h1_parts.append(data)
        self.text_chunks.append(data)
        if self._active_role is not None:
            self._active_turn_chunks.append(data)


def extract_urls_from_text(text: str) -> list[str]:
    """Extract unique http(s) URLs from a message or note while trimming trailing punctuation."""
    seen: set[str] = set()
    urls: list[str] = []
    for match in _URL_REGEX.findall(text):
        cleaned = match.rstrip(".,;:!?)]}")
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            urls.append(cleaned)
    return urls


def classify_source_type(url: str) -> str:
    """Classify a public share or research URL by host/path pattern."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.lower()

    if host == "share.gemini.google" or (
        host in {"g.co", "gemini.google.com"} and ("/share/" in path or host == "g.co")
    ):
        return "gemini_share"
    if host in {"chatgpt.com", "chat.openai.com"} and "/share/" in path:
        return "chatgpt_share"
    if host == "claude.ai" and "/share/" in path:
        return "claude_share"
    if host == "docs.google.com" and "/document/d/" in path:
        return "google_doc"
    if host == "github.com":
        return "github"
    if host in {"arxiv.org", "scholar.google.com"}:
        return "research_paper"
    return "web_article"


def normalize_fetch_url(url: str) -> str:
    """Convert supported share URLs into cleaner machine-readable fetch URLs."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host == "docs.google.com":
        match = _GOOGLE_DOC_ID_REGEX.search(parsed.path)
        if match:
            doc_id = match.group(1)
            return f"https://docs.google.com/document/d/{doc_id}/export?format=txt"
    return url


def _is_private_or_reserved_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_public_url(url: str, *, resolve_dns: bool = False) -> str:
    """Validate that a URL is an http(s) public link and not targeting local/private networks."""
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"}:
        raise PublicLinkError("Only public http:// and https:// links are supported.")
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise PublicLinkError("URL must include a hostname.")
    if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith(".local"):
        raise PublicLinkError(f"Refusing non-public hostname: {hostname}")

    try:
        parsed_ip = ipaddress.ip_address(hostname)
    except ValueError:
        parsed_ip = None
    if parsed_ip is not None and _is_private_or_reserved_ip(str(parsed_ip)):
        raise PublicLinkError(f"Refusing private or loopback IP address: {hostname}")

    if resolve_dns:
        try:
            infos = socket.getaddrinfo(hostname, None)
        except socket.gaierror as exc:
            raise PublicLinkError(f"Could not resolve hostname {hostname}: {exc}") from exc
        for info in infos:
            addr = info[4][0]
            if _is_private_or_reserved_ip(addr):
                raise PublicLinkError(
                    f"Refusing hostname {hostname} resolving to private IP {addr}."
                )

    return cleaned


def default_http_fetcher(url: str, timeout: int = DEFAULT_TIMEOUT_SECONDS) -> FetchedResponse:
    """Fetch a public URL using Python stdlib urllib with size and timeout caps."""
    request = Request(
        url,
        headers={
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": "text/html,text/plain,application/xhtml+xml;q=0.9,*/*;q=0.8",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raw = raw[:MAX_RESPONSE_BYTES]
            content_type = response.headers.get("Content-Type", "text/plain")
            charset = response.headers.get_content_charset() or "utf-8"
            body = raw.decode(charset, errors="replace")
            return FetchedResponse(
                final_url=response.geturl(),
                status_code=getattr(response, "status", 200),
                content_type=content_type,
                body=body,
            )
    except HTTPError as exc:
        raise PublicLinkError(f"HTTP {exc.code} while fetching {url}") from exc
    except URLError as exc:
        raise PublicLinkError(f"Network error while fetching {url}: {exc.reason}") from exc


def _collapse_lines(raw_text: str) -> str:
    lines = [re.sub(r"\s+", " ", line).strip() for line in raw_text.splitlines()]
    non_empty = [line for line in lines if line]
    return "\n".join(non_empty)


def _extract_action_items(text: str, limit: int = 12) -> list[str]:
    items: list[str] = []
    seen: set[str] = set()
    for line in text.splitlines():
        match = _ACTION_LINE_REGEX.match(line)
        if not match:
            continue
        item = match.group(1).strip()
        if item and item.lower() not in seen:
            seen.add(item.lower())
            items.append(item)
            if len(items) >= limit:
                break
    return items


def _build_excerpt(text: str, max_chars: int = 500) -> str:
    flat = re.sub(r"\s+", " ", text).strip()
    if len(flat) <= max_chars:
        return flat
    return flat[: max_chars - 1].rstrip() + "…"


def _format_turns_markdown(turns: list[tuple[str, str]]) -> str:
    blocks = [f"### {role}\n\n{body}" for role, body in turns]
    return "\n\n".join(blocks)


def _looks_like_spa_shell(
    raw_html: str, title: str, cleaned_text: str, paragraph_count: int, turns_count: int
) -> bool:
    """Detect client-rendered SPA shells (such as unrendered Gemini BardChatUi shares)."""
    normalized_title = title.lstrip("\u200e\u200f").strip().lower()
    if turns_count > 0:
        return False
    if "BardChatUi" in raw_html and paragraph_count == 0:
        return True
    if normalized_title in _GENERIC_SHELL_TITLES and paragraph_count == 0:
        return True
    lower_body = cleaned_text.lower()
    if len(cleaned_text) < 60 and any(marker in lower_body for marker in _AUTH_WALL_MARKERS):
        return True
    return False


def _should_use_browser_first(url: str, source_type: str) -> bool:
    if source_type in {"gemini_share", "chatgpt_share", "claude_share"}:
        return True
    host = (urlparse(url).hostname or "").lower()
    return host == "share.gemini.google"


def _parse_response(
    *,
    validated_url: str,
    fetch_url: str,
    source_type: str,
    response: FetchedResponse,
    max_content_chars: int,
    rendered_with_browser: bool,
) -> tuple[PublicLinkDocument, bool]:
    content_type = response.content_type.lower()
    is_spa_shell = False

    if "html" in content_type or "<html" in response.body[:500].lower():
        parser = _HTMLContentExtractor()
        parser.feed(response.body)

        first_h1 = "".join(parser.h1_parts).strip()
        raw_title = (
            first_h1
            or parser.meta.get("og:title")
            or parser.meta.get("twitter:title")
            or "".join(parser.title_parts).strip()
            or urlparse(validated_url).hostname
            or validated_url
        )
        title = raw_title.lstrip("\u200e\u200f").strip()
        description = parser.meta.get("og:description") or parser.meta.get("description") or ""
        if parser.turns:
            cleaned_text = _format_turns_markdown(parser.turns)
        else:
            cleaned_text = _collapse_lines("".join(parser.text_chunks))

        is_spa_shell = _looks_like_spa_shell(
            response.body, title, cleaned_text, parser.paragraph_count, len(parser.turns)
        )
    else:
        cleaned_text = _collapse_lines(response.body)
        first_line = cleaned_text.splitlines()[0] if cleaned_text else ""
        title = (first_line[:120] if first_line else urlparse(validated_url).hostname) or (
            validated_url
        )
        description = ""

    trimmed_content = cleaned_text[:max_content_chars]
    excerpt_source = (
        trimmed_content
        if (not description or description.strip().lower() == "created with gemini")
        else description
    )
    excerpt = _build_excerpt(excerpt_source, max_chars=500)
    action_items = _extract_action_items(trimmed_content)

    readable = True
    warning: str | None = None
    if is_spa_shell:
        readable = False
        warning = (
            "Page appears to require JavaScript or sign-in to render full content. "
            "Run with --render-js always (Playwright) to extract the full conversation."
        )
    elif not cleaned_text and not description:
        readable = False
        warning = "No readable text could be extracted from this public link."

    doc = PublicLinkDocument(
        url=validated_url,
        fetch_url=fetch_url,
        source_type=source_type,
        title=re.sub(r"\s+", " ", title).strip(),
        description=re.sub(r"\s+", " ", description).strip(),
        excerpt=excerpt,
        content=trimmed_content,
        action_items=action_items,
        readable=readable,
        warning=warning,
        rendered_with_browser=rendered_with_browser,
    )
    return doc, is_spa_shell


def read_public_link(
    url: str,
    *,
    fetcher: Fetcher | None = None,
    browser_fetcher: Fetcher | None = None,
    render_js: RenderJSMode = "auto",
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    resolve_dns: bool = False,
    max_content_chars: int = 200_000,
) -> PublicLinkDocument:
    """Validate, fetch (with optional Playwright JS rendering), and extract content."""
    validated_url = validate_public_url(url, resolve_dns=resolve_dns)
    fetch_url = normalize_fetch_url(validated_url)
    source_type = classify_source_type(validated_url)

    def _get_browser_fetcher() -> Fetcher:
        if browser_fetcher is not None:
            return browser_fetcher
        from public_link_enable.browser_fetcher import fetch_with_playwright

        return fetch_with_playwright

    # If a custom HTTP fetcher is injected (e.g., unit tests) and browser_fetcher is not,
    # respect render_js="never" or fall back cleanly without launching a real browser.
    use_browser_first = render_js == "always" or (
        render_js == "auto"
        and _should_use_browser_first(validated_url, source_type)
        and (browser_fetcher is not None or fetcher is None)
    )

    if use_browser_first:
        active_browser = _get_browser_fetcher()
        response = active_browser(fetch_url, timeout)
        doc, _ = _parse_response(
            validated_url=validated_url,
            fetch_url=fetch_url,
            source_type=source_type,
            response=response,
            max_content_chars=max_content_chars,
            rendered_with_browser=True,
        )
        return doc

    active_fetcher = fetcher or default_http_fetcher
    response = active_fetcher(fetch_url, timeout)
    doc, is_spa_shell = _parse_response(
        validated_url=validated_url,
        fetch_url=fetch_url,
        source_type=source_type,
        response=response,
        max_content_chars=max_content_chars,
        rendered_with_browser=False,
    )

    if is_spa_shell and render_js == "auto" and (browser_fetcher is not None or fetcher is None):
        active_browser = _get_browser_fetcher()
        rendered_response = active_browser(fetch_url, timeout)
        doc, _ = _parse_response(
            validated_url=validated_url,
            fetch_url=fetch_url,
            source_type=source_type,
            response=rendered_response,
            max_content_chars=max_content_chars,
            rendered_with_browser=True,
        )

    return doc
