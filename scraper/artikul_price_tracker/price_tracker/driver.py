"""Firefox WebDriver construction. Options are built separately so they can be unit-tested."""

from __future__ import annotations

import logging
import subprocess
from urllib.parse import urlparse

from selenium import webdriver
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.firefox.service import Service
from selenium.webdriver.remote.webdriver import WebDriver

from .config import Settings

log = logging.getLogger(__name__)


def _proxy_prefs(proxy: str) -> dict:
    """'host:port' or 'http://host:port' -> Firefox proxy preferences."""
    parsed = urlparse(proxy if "://" in proxy else f"http://{proxy}")
    if not parsed.hostname or not parsed.port:
        raise ValueError(f"Invalid proxy '{proxy}', expected host:port")
    return {
        "network.proxy.type": 1,
        "network.proxy.http": parsed.hostname,
        "network.proxy.http_port": parsed.port,
        "network.proxy.ssl": parsed.hostname,
        "network.proxy.ssl_port": parsed.port,
    }


def build_options(settings: Settings) -> Options:
    options = Options()
    if settings.headless:
        options.add_argument("-headless")
    if settings.firefox_binary:
        options.binary_location = str(settings.firefox_binary)
    if settings.profile_dir:
        settings.profile_dir.mkdir(parents=True, exist_ok=True)
        options.add_argument("-profile")
        options.add_argument(str(settings.profile_dir.resolve()))

    prefs: dict = {
        "dom.webnotifications.enabled": False,
        "dom.push.enabled": False,
        "webgl.disabled": True,
        "media.autoplay.default": 5,                 # 5 = block all autoplay
        "intl.accept_languages": f"{settings.locale},{settings.locale.split('-')[0]}",
        "general.useragent.locale": settings.locale,
    }
    if settings.disable_cache:
        prefs.update({
            "browser.cache.disk.enable": False,
            "browser.cache.memory.enable": False,
            "browser.cache.offline.enable": False,
            "network.http.use-cache": False,
        })
    if settings.tracking_protection:
        prefs.update({
            "privacy.trackingprotection.enabled": True,
            "privacy.donottrackheader.enabled": True,
        })
    if settings.user_agent:
        prefs["general.useragent.override"] = settings.user_agent
    if settings.proxy:
        prefs.update(_proxy_prefs(settings.proxy))

    for key, value in prefs.items():
        options.set_preference(key, value)
    return options


def build_driver(settings: Settings) -> WebDriver:
    """Create a configured Firefox driver.

    With no ``geckodriver_path`` Selenium Manager locates/downloads geckodriver,
    so no platform-specific binary has to live in the repository.
    """
    service_kwargs: dict = {"log_output": subprocess.DEVNULL}
    if settings.geckodriver_path:
        service_kwargs["executable_path"] = str(settings.geckodriver_path)

    driver = webdriver.Firefox(service=Service(**service_kwargs), options=build_options(settings))
    driver.set_page_load_timeout(settings.page_load_timeout)
    log.debug("Firefox started (headless=%s)", settings.headless)
    return driver
