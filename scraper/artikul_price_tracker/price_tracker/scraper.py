"""Browser-driven scraping with retries, driver recovery and per-article isolation."""

from __future__ import annotations

import logging
import random
import re
import time
from typing import Callable, Iterable, Iterator

from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import WebDriverWait

from .config import Settings
from .driver import build_driver
from .marketplaces import Marketplace
from .models import ProductSnapshot, Status
from .parser import parse_product

log = logging.getLogger(__name__)


class ScrapeError(Exception):
    """Base class for expected scraping failures."""


class BlockedError(ScrapeError):
    """Anti-bot page / captcha / access denied."""


class PageNotFoundError(ScrapeError):
    """The marketplace says this product does not exist (not worth retrying)."""


class SiteUnreachableError(ScrapeError):
    """Network-level failure (DNS, refused connection, proxy down...). The browser itself is fine."""


# Firefox reports network failures as "Reached error page: about:neterror?e=<code>&..."
# (Chromium-style drivers use "net::ERR_...").
_NET_ERROR_CODE = re.compile(r"about:neterror\?e=(\w+)", re.IGNORECASE)


def _network_error_code(exc: WebDriverException) -> str | None:
    message = exc.msg or str(exc)
    match = _NET_ERROR_CODE.search(message)
    if match:
        return match.group(1)
    if "net::err_" in message.lower():
        return "net_error"
    return None


_ABORTABLE = frozenset({Status.BLOCKED, Status.UNREACHABLE})


def _any_present(selectors: Iterable[str]) -> Callable[[WebDriver], bool]:
    selectors = tuple(selectors)

    def condition(driver: WebDriver) -> bool:
        return any(driver.find_elements(By.CSS_SELECTOR, s) for s in selectors)

    return condition


class PriceScraper:
    """Context manager that owns one browser and scrapes articles one by one."""

    def __init__(
        self,
        settings: Settings,
        marketplace: Marketplace,
        driver_factory: Callable[[Settings], WebDriver] = build_driver,
        sleep: Callable[[float], None] = time.sleep,
        uniform: Callable[[float, float], float] = random.uniform,
    ) -> None:
        self.settings = settings
        self.marketplace = marketplace
        self._driver_factory = driver_factory
        self._sleep = sleep
        self._uniform = uniform
        self._driver: WebDriver | None = None
        self._human_gave_up = False     # the person did not pass a security check in time

    # ---- driver lifecycle -------------------------------------------------
    def __enter__(self) -> "PriceScraper":
        self._ensure_driver()   # fail fast with a clear error if Firefox/geckodriver is broken
        return self

    def __exit__(self, *exc_info) -> None:
        self._quit_driver()

    def _ensure_driver(self) -> WebDriver:
        """Start the browser, retrying once: Firefox sometimes dies on launch (stale lock, update)."""
        if self._driver is None:
            attempts = self.settings.driver_start_attempts
            for attempt in range(1, attempts + 1):
                try:
                    self._driver = self._driver_factory(self.settings)
                    break
                except Exception as exc:  # noqa: BLE001
                    if attempt == attempts:
                        raise
                    log.warning("Browser failed to start (attempt %d/%d): %s", attempt, attempts, exc)
                    self._sleep(3)
        return self._driver

    def _quit_driver(self) -> None:
        driver, self._driver = self._driver, None
        if driver is not None:
            try:
                driver.quit()
            except Exception:  # noqa: BLE001 - a dead browser must not mask the real error
                log.debug("driver.quit() failed", exc_info=True)

    # ---- public API ---------------------------------------------------------
    def iter_scrape(self, articles: Iterable[str]) -> Iterator[ProductSnapshot]:
        """Yield one snapshot per article as soon as it is ready (so partial results survive)."""
        failures_in_a_row = 0
        for index, article in enumerate(articles):
            if index:
                self._pause()
            snapshot = self.fetch(article)
            yield snapshot

            if snapshot.status in _ABORTABLE:
                failures_in_a_row += 1
            else:
                failures_in_a_row = 0
            if failures_in_a_row >= self.settings.abort_after_blocks:
                log.error("%d articles in a row were %s - stopping (no point in hammering the site). "
                          "Check internet/VPN/proxy, or increase the pauses and wait a while.",
                          failures_in_a_row, snapshot.status.value)
                return

    def fetch(self, article: str) -> ProductSnapshot:
        """Scrape one article. Never raises for ordinary failures; returns a failed snapshot."""
        url = self.marketplace.build_url(article)
        attempts = self.settings.max_retries
        status, error = Status.ERROR, "unknown error"

        for attempt in range(1, attempts + 1):
            try:
                return self._fetch_once(article, url)
            except PageNotFoundError as exc:
                return self._failed(article, url, Status.NOT_FOUND, str(exc))
            except BlockedError as exc:
                status, error = Status.BLOCKED, str(exc)
            except SiteUnreachableError as exc:   # browser is healthy: do NOT restart it
                status, error = Status.UNREACHABLE, str(exc)
            except ScrapeError as exc:            # expected failure (e.g. unknown layout): no traceback
                status, error = Status.ERROR, str(exc)
            except TimeoutException as exc:
                status, error = Status.ERROR, f"timeout: {exc.msg or 'page did not load in time'}"
            except WebDriverException as exc:
                status, error = Status.ERROR, f"browser error: {exc.msg or type(exc).__name__}"
                log.warning("Browser problem, restarting driver")
                self._quit_driver()      # next attempt builds a fresh session
            except Exception as exc:     # noqa: BLE001 - isolate one bad article from the batch
                status, error = Status.ERROR, f"{type(exc).__name__}: {exc}"
                log.exception("Unexpected error while scraping %s", article)

            log.warning("Article %s, attempt %d/%d failed: %s", article, attempt, attempts, error)
            if attempt < attempts:
                # After a security check hammering makes things worse: back off 5x longer.
                factor = 5 if status is Status.BLOCKED else 1
                self._sleep(self.settings.retry_backoff * factor * 2 ** (attempt - 1))

        return self._failed(article, url, status, error)

    # ---- internals ----------------------------------------------------------
    def _fetch_once(self, article: str, url: str) -> ProductSnapshot:
        driver = self._ensure_driver()
        mp, s = self.marketplace, self.settings

        log.info("Fetching %s", url)
        try:
            driver.get(url)
        except TimeoutException:
            raise
        except WebDriverException as exc:
            code = _network_error_code(exc)
            if code is None:
                raise
            raise SiteUnreachableError(
                f"site unreachable ({code}): check internet / VPN / TRACKER_PROXY") from None
        self._check_page(driver)

        try:
            WebDriverWait(driver, s.element_timeout).until(_any_present(mp.ready_selectors))
        except TimeoutException:
            self._raise_if_special_page(driver)
            self._dump_debug(driver, article, "ready selectors not found")
            raise TimeoutException("product page did not render "
                                   "(wrong article, geo-block or changed layout)") from None

        # The header renders before the price block: wait for price OR "sold out",
        # otherwise a slow price would be recorded as "no price".
        if s.data_timeout:
            try:
                WebDriverWait(driver, s.data_timeout).until(_any_present(mp.data_selectors))
            except TimeoutException:
                log.debug("No price/sold-out block for %s within %ss", article, s.data_timeout)

        snapshot = parse_product(driver.page_source, article, url, mp)
        failed = snapshot.status is not Status.OK
        if failed:
            self._raise_if_special_page(driver)     # a security-check page explains "no price" best
        if failed or s.save_html:                   # one dump per fetch, never two
            self._dump_debug(driver, article, snapshot.error or "saved on request (--save-html)",
                             level=logging.WARNING if failed else logging.INFO)
        if failed:
            raise ScrapeError(snapshot.error or "parse failed")
        return snapshot

    def _raise_if_special_page(self, driver: WebDriver) -> None:
        mp = self.marketplace
        title = (driver.title or "").lower()
        if any(marker in title for marker in mp.blocked_markers):
            raise BlockedError(f"anti-bot page detected (title: '{driver.title}')")
        if mp.blocked_source_markers:
            source = (driver.page_source or "").lower()
            if any(marker in source for marker in mp.blocked_source_markers):
                raise BlockedError("security-check page detected (the site wants to verify you are human)")
        if any(marker in title for marker in mp.not_found_markers):
            raise PageNotFoundError("marketplace reports that the product does not exist")

    def _check_page(self, driver: WebDriver) -> None:
        """Raise for special pages; a security check gets a chance to be passed by a human."""
        try:
            self._raise_if_special_page(driver)
        except BlockedError:
            if not self._wait_for_human(driver):
                raise

    def _wait_for_human(self, driver: WebDriver) -> bool:
        """Visible browser only: let the person tick the checkbox, then carry on.

        This does not solve or bypass anything - the verification is done by the user.
        Returns True once the check page is gone.
        """
        s = self.settings
        if s.headless or s.challenge_wait <= 0 or self._human_gave_up:
            return False
        log.warning("Security check detected. Please pass it in the browser window - "
                    "waiting up to %d s...", s.challenge_wait)
        for _ in range(int(s.challenge_wait)):
            self._sleep(1)
            try:
                self._raise_if_special_page(driver)
            except BlockedError:
                continue
            except PageNotFoundError:
                return True
            log.info("Security check passed, continuing")
            return True
        self._human_gave_up = True          # do not make the person wait again in this run
        log.warning("The security check was not passed in time")
        return False

    def _dump_debug(self, driver: WebDriver, article: str, reason: str, level: int = logging.WARNING) -> None:
        """Best-effort: save the page HTML so selectors can be fixed from real data.

        One file per article (overwritten by the next attempt), never raises.
        """
        directory = self.settings.debug_dir
        if directory is None:
            return
        try:
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / f"{self.marketplace.name}_{article}.html"
            header = f"<!-- {reason} | title: {driver.title!r} | url: {driver.current_url} -->\n" \
                if hasattr(driver, "current_url") else f"<!-- {reason} | title: {driver.title!r} -->\n"
            path.write_text(header + driver.page_source, encoding="utf-8")
            log.log(level, "Page HTML saved: %s", path)
        except Exception:  # noqa: BLE001 - diagnostics must never break scraping
            log.debug("Could not save debug HTML", exc_info=True)

    def _pause(self) -> None:
        delay = self._uniform(self.settings.min_pause, self.settings.max_pause)
        log.debug("Sleeping %.2fs", delay)
        self._sleep(delay)

    def _failed(self, article: str, url: str, status: Status, error: str) -> ProductSnapshot:
        return ProductSnapshot(article=article, marketplace=self.marketplace.name,
                               url=url, status=status, error=error)
