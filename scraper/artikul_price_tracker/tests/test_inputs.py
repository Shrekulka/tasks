import pytest

from price_tracker.inputs import load_articles
from price_tracker.marketplaces import WILDBERRIES, get_marketplace


def test_mixed_tokens_comments_dedup(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text(
        "# comment\n13158614\n\nhttps://www.wildberries.ru/catalog/87654321/detail.aspx  # inline\n"
        "13158614, 555\nbad-token\n", encoding="utf-8")
    assert load_articles(WILDBERRIES, f, extra=["999", "555"]) == ["999", "555", "13158614", "87654321"]


def test_missing_file_ok_when_cli_articles_given(tmp_path):
    assert load_articles(WILDBERRIES, tmp_path / "nope.txt", extra=["1"]) == ["1"]


def test_missing_file_without_articles_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_articles(WILDBERRIES, tmp_path / "nope.txt")


def test_unknown_marketplace():
    with pytest.raises(ValueError, match="Available: foxtrot, rozetka, wildberries"):
        get_marketplace("nope")
