"""Browser connection manager supporting CDP attach, persistent profile, and isolated runs."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from playwright.sync_api import Browser, BrowserContext, Page, Playwright, sync_playwright


class BrowserSessionManager:
    """Opens or attaches to a Playwright BrowserContext."""

    def __init__(
        self,
        form_url: str,
        cdp_url: str = "",
        user_data_dir: Path | None = None,
        headless: bool = False,
    ) -> None:
        self.form_url = form_url
        self.cdp_url = cdp_url.strip()
        self.user_data_dir = user_data_dir
        self.headless = headless

    @contextmanager
    def open_page(self) -> Iterator[Page]:
        """Yield a Playwright Page attached to CDP, persistent profile, or fresh browser."""
        pw: Playwright = sync_playwright().start()
        browser: Browser | None = None
        context: BrowserContext | None = None
        should_close_browser = True
        try:
            if self.cdp_url:
                browser = pw.chromium.connect_over_cdp(self.cdp_url)
                should_close_browser = False  # Never kill the operator's own browser
                context = browser.contexts[0] if browser.contexts else browser.new_context()
                page = self._find_or_open_target_page(context)
            elif self.user_data_dir:
                self.user_data_dir.mkdir(parents=True, exist_ok=True)
                context = pw.chromium.launch_persistent_context(
                    user_data_dir=str(self.user_data_dir),
                    headless=self.headless,
                    viewport={"width": 1280, "height": 900},
                )
                page = context.pages[0] if context.pages else context.new_page()
                if not page.url.startswith(self.form_url):
                    page.goto(self.form_url, wait_until="domcontentloaded")
            else:
                browser = pw.chromium.launch(headless=self.headless)
                context = browser.new_context(viewport={"width": 1280, "height": 900})
                page = context.new_page()
                page.goto(self.form_url, wait_until="domcontentloaded")

            yield page
        finally:
            if should_close_browser:
                if context is not None and browser is None:
                    context.close()
                if browser is not None:
                    browser.close()
            pw.stop()

    def _find_or_open_target_page(self, context: BrowserContext) -> Page:
        target_base = self.form_url.rstrip("/")
        for page in context.pages:
            if page.url.rstrip("/").startswith(target_base):
                page.bring_to_front()
                return page
        page = context.new_page()
        page.goto(self.form_url, wait_until="domcontentloaded")
        return page
