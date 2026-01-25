"""
Screenshot Tool for UI Components using Playwright.

This module provides basic screenshot capability for capturing UI components
during testing and debugging.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from orchestrator.ui.environment import check_environment, EnvironmentStatus


@dataclass
class ScreenshotOptions:
    """Options for taking screenshots."""
    full_page: bool = False
    clip_x: Optional[int] = None
    clip_y: Optional[int] = None
    clip_width: Optional[int] = None
    clip_height: Optional[int] = None
    quality: int = 80
    file_type: str = "png"  # png or jpeg


@dataclass
class ScreenshotResult:
    """Result of a screenshot operation."""
    success: bool
    path: Optional[Path] = None
    error_message: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None


class ScreenshotTool:
    """
    Tool for capturing screenshots of web pages and UI components.

    Uses Playwright for browser automation. Requires Playwright to be
    installed and browsers to be available.
    """

    def __init__(self, browser_type: str = "chromium", headless: bool = True):
        """
        Initialize the screenshot tool.

        Args:
            browser_type: Browser to use (chromium, firefox, webkit)
            headless: Run browser in headless mode
        """
        self.browser_type = browser_type
        self.headless = headless
        self._browser = None
        self._context = None

    def check_ready(self) -> EnvironmentStatus:
        """Check if the environment is ready for screenshots."""
        return check_environment()

    def _ensure_browser(self):
        """Ensure browser is launched."""
        if self._browser is not None:
            return

        status = self.check_ready()
        if not status.ready:
            raise RuntimeError(f"Environment not ready: {status.error_message}")

        try:
            from playwright.sync_api import sync_playwright
            self._playwright = sync_playwright().start()

            if self.browser_type == "chromium":
                self._browser = self._playwright.chromium.launch(headless=self.headless)
            elif self.browser_type == "firefox":
                self._browser = self._playwright.firefox.launch(headless=self.headless)
            elif self.browser_type == "webkit":
                self._browser = self._playwright.webkit.launch(headless=self.headless)
            else:
                raise ValueError(f"Unknown browser type: {self.browser_type}")

            self._context = self._browser.new_context()
        except Exception as e:
            raise RuntimeError(f"Failed to launch browser: {e}")

    def capture_url(
        self,
        url: str,
        output_path: Path,
        options: Optional[ScreenshotOptions] = None
    ) -> ScreenshotResult:
        """
        Capture a screenshot of a URL.

        Args:
            url: URL to capture
            output_path: Path to save the screenshot
            options: Screenshot options

        Returns:
            ScreenshotResult with operation outcome
        """
        options = options or ScreenshotOptions()

        try:
            self._ensure_browser()
            page = self._context.new_page()

            try:
                page.goto(url, wait_until="networkidle")

                screenshot_kwargs = {
                    "path": str(output_path),
                    "full_page": options.full_page,
                    "type": options.file_type,
                }

                if options.file_type == "jpeg":
                    screenshot_kwargs["quality"] = options.quality

                if all(v is not None for v in [
                    options.clip_x, options.clip_y,
                    options.clip_width, options.clip_height
                ]):
                    screenshot_kwargs["clip"] = {
                        "x": options.clip_x,
                        "y": options.clip_y,
                        "width": options.clip_width,
                        "height": options.clip_height,
                    }

                page.screenshot(**screenshot_kwargs)

                # Get viewport size
                viewport = page.viewport_size

                return ScreenshotResult(
                    success=True,
                    path=output_path,
                    width=viewport["width"] if viewport else None,
                    height=viewport["height"] if viewport else None
                )
            finally:
                page.close()

        except Exception as e:
            return ScreenshotResult(
                success=False,
                error_message=str(e)
            )

    def capture_html(
        self,
        html_content: str,
        output_path: Path,
        options: Optional[ScreenshotOptions] = None
    ) -> ScreenshotResult:
        """
        Capture a screenshot of HTML content.

        Args:
            html_content: HTML string to render
            output_path: Path to save the screenshot
            options: Screenshot options

        Returns:
            ScreenshotResult with operation outcome
        """
        options = options or ScreenshotOptions()

        try:
            self._ensure_browser()
            page = self._context.new_page()

            try:
                page.set_content(html_content, wait_until="networkidle")

                screenshot_kwargs = {
                    "path": str(output_path),
                    "full_page": options.full_page,
                    "type": options.file_type,
                }

                if options.file_type == "jpeg":
                    screenshot_kwargs["quality"] = options.quality

                page.screenshot(**screenshot_kwargs)

                viewport = page.viewport_size

                return ScreenshotResult(
                    success=True,
                    path=output_path,
                    width=viewport["width"] if viewport else None,
                    height=viewport["height"] if viewport else None
                )
            finally:
                page.close()

        except Exception as e:
            return ScreenshotResult(
                success=False,
                error_message=str(e)
            )

    def close(self):
        """Close the browser and cleanup resources."""
        if self._context:
            self._context.close()
            self._context = None
        if self._browser:
            self._browser.close()
            self._browser = None
        if hasattr(self, '_playwright') and self._playwright:
            self._playwright.stop()
            self._playwright = None

    def __enter__(self):
        """Context manager entry."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        self.close()
        return False
