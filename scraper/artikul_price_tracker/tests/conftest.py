import sys
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from price_tracker.config import Settings  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


def fixture_html(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class _FakeElement:
    pass


class FakeDriver:
    """Minimal Selenium stand-in backed by BeautifulSoup. `pages` maps URL -> (title, html)
    or an Exception instance/class to raise from get()."""

    def __init__(self, pages):
        self.pages = pages
        self.page_source = ""
        self.title = ""
        self.visited = []
        self.quit_called = False

    def get(self, url):
        self.visited.append(url)
        page = self.pages[url]
        if isinstance(page, list):           # sequence of outcomes, one per call
            page = page.pop(0)
        if isinstance(page, BaseException) or (isinstance(page, type) and issubclass(page, BaseException)):
            raise page
        self.title, self.page_source = page

    def find_elements(self, by, selector):
        soup = BeautifulSoup(self.page_source, "html.parser")
        return [_FakeElement() for _ in soup.select(selector)]

    def quit(self):
        self.quit_called = True


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None,
        input_file=tmp_path / "articles.txt",
        output_file=tmp_path / "out" / "report.xlsx",
        history_file=tmp_path / "out" / "history.csv",
        debug_dir=tmp_path / "debug",
        element_timeout=0.2, data_timeout=0.1, page_load_timeout=1,
        max_retries=3, retry_backoff=0, min_pause=0, max_pause=0,
    )
