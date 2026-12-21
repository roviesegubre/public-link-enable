"""Playwright headless browser fetcher for JavaScript-rendered share links."""

from __future__ import annotations

import os
from collections.abc import Sequence

from public_link_enable.reader import (
    DEFAULT_TIMEOUT_SECONDS,
    FetchedResponse,
    PublicLinkError,
)

# Hosts whose public share pages render conversation content client-side via JS.
JS_RENDERED_HOSTS = frozenset(
    {
        "share.gemini.google",
        "gemini.google.com",
        "chatgpt.com",
        "chat.openai.com",
        "claude.ai",
    }
)

# Selectors waited on (first match wins) before capturing rendered DOM.
DEFAULT_READY_SELECTORS: tuple[str, ...] = (
    "share-turn-viewer",
    "user-query",
    "model-response",
    "message-content",
    "[data-message-author-role]",
    "article",
    "main",
)


def find_chromium_executable() -> str | None:
    """Return an explicit CHROMIUM_EXECUTABLE_PATH override if configured."""
    env_path = os.environ.get("CHROMIUM_EXECUTABLE_PATH")
    if env_path and os.path.exists(env_path):
        return env_path
    return None


def fetch_with_playwright(
    url: str,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    *,
    ready_selectors: Sequence[str] = DEFAULT_READY_SELECTORS,
    settle_ms: int = 2500,
    executable_path: str | None = None,
) -> FetchedResponse:
    """Render a public URL in headless Chromium via Playwright and return the hydrated HTML."""
    try:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise PublicLinkError(
            "Playwright is required to read JavaScript-rendered links like share.gemini.google. "
            "Install it with: uv sync --extra browser"
        ) from exc

    nav_timeout_ms = max(45, timeout) * 1000
    chrome_path = executable_path or find_chromium_executable()
    launch_kwargs: dict[str, object] = {
        "headless": True,
        "args": [
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-blink-features=AutomationControlled",
        ],
    }
    if chrome_path:
        launch_kwargs["executable_path"] = chrome_path

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(**launch_kwargs)
            try:
                context = browser.new_context(
                    viewport={"width": 1280, "height": 900},
                    locale="en-US",
                )
                page = context.new_page()
                response = page.goto(url, wait_until="commit", timeout=nav_timeout_ms)
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=min(nav_timeout_ms, 25000))
                except PlaywrightTimeoutError:
                    pass
                try:
                    page.wait_for_load_state("networkidle", timeout=15000)
                except PlaywrightTimeoutError:
                    pass

                combined_selector = ", ".join(ready_selectors)
                if combined_selector:
                    try:
                        page.wait_for_selector(combined_selector, timeout=15000)
                    except PlaywrightTimeoutError:
                        pass

                if settle_ms > 0:
                    page.wait_for_timeout(settle_ms)

                rendered_html = page.content()
                final_url = page.url
                status_code = response.status if response is not None else 200
            finally:
                browser.close()
    except PublicLinkError:
        raise
    except Exception as exc:
        raise PublicLinkError(f"Playwright failed while rendering {url}: {exc}") from exc

    return FetchedResponse(
        final_url=final_url,
        status_code=status_code,
        content_type="text/html; charset=utf-8",
        body=rendered_html,
    )
