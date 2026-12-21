"""Public link validation, fetching, and content extraction."""

from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

DEFAULT_USER_AGENT = "public-link-enable/0.2 (+https://github.com/roviesegubre/public-link-enable)"
DEFAULT_TIMEOUT_SECONDS = 15
MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB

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


class PublicLinkError(ValueError):
    """Raised when a URL is invalid, unsafe, or cannot be fetched."""


@dataclass(slots=True)
class FetchedResponse:
    """Raw HTTP response returned by a fetcher."""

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

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


Fetcher = Callable[[str, int], FetchedResponse]


class _HTMLContentExtractor(HTMLParser):
    """Lightweight stdlib HTML parser that extracts title, meta tags, and readable text."""

    _SKIP_TAGS = frozenset({"script", "style", "noscript", "svg", "nav", "footer", "iframe"})
    _BLOCK_TAGS = frozenset(
        {"p", "div", "section", "article", "li", "br", "h1", "h2", "h3", "h4", "tr", "pre"}
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self._in_h1 = False
        self.title_parts: list[str] = []
        self.h1_parts: list[str] = []
        self.meta: dict[str, str] = {}
        self.text_chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        if lower in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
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
        elif lower in self._BLOCK_TAGS:
            self.text_chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in self._SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if lower == "title":
            self._in_title = False
        elif lower == "h1":
            self._in_h1 = False
        elif lower in self._BLOCK_TAGS and self._skip_depth == 0:
            self.text_chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            self.title_parts.append(data)
            return
        if self._in_h1:
            self.h1_parts.append(data)
        self.text_chunks.append(data)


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

    if host in {"g.co", "gemini.google.com"} and ("/share/" in path or host == "g.co"):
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


def _extract_action_items(text: str, limit: int = 8) -> list[str]:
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


def read_public_link(
    url: str,
    *,
    fetcher: Fetcher | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    resolve_dns: bool = False,
    max_content_chars: int = 4000,
) -> PublicLinkDocument:
    """Validate, fetch, and extract structured content from a public link."""
    validated_url = validate_public_url(url, resolve_dns=resolve_dns)
    fetch_url = normalize_fetch_url(validated_url)
    source_type = classify_source_type(validated_url)

    active_fetcher = fetcher or default_http_fetcher
    response = active_fetcher(fetch_url, timeout)

    content_type = response.content_type.lower()
    if "html" in content_type or "<html" in response.body[:500].lower():
        parser = _HTMLContentExtractor()
        parser.feed(response.body)
        title = (
            parser.meta.get("og:title")
            or parser.meta.get("twitter:title")
            or "".join(parser.title_parts).strip()
            or "".join(parser.h1_parts).strip()
            or urlparse(validated_url).hostname
            or validated_url
        )
        description = parser.meta.get("og:description") or parser.meta.get("description") or ""
        cleaned_text = _collapse_lines("".join(parser.text_chunks))
    else:
        cleaned_text = _collapse_lines(response.body)
        first_line = cleaned_text.splitlines()[0] if cleaned_text else ""
        title = (first_line[:120] if first_line else urlparse(validated_url).hostname) or (
            validated_url
        )
        description = ""

    trimmed_content = cleaned_text[:max_content_chars]
    excerpt = _build_excerpt(description or trimmed_content, max_chars=500)
    action_items = _extract_action_items(trimmed_content)

    lower_body = cleaned_text.lower()
    readable = True
    warning: str | None = None
    if len(cleaned_text) < 40 and any(marker in lower_body for marker in _AUTH_WALL_MARKERS):
        readable = False
        warning = (
            "Page appears to require JavaScript or sign-in to render full content. "
            "Metadata and link were preserved."
        )
    elif not cleaned_text and not description:
        readable = False
        warning = "No readable text could be extracted from this public link."

    return PublicLinkDocument(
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
    )
