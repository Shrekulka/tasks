"""Regression tests built from pages saved by a real run (trimmed to the relevant blocks, except
rozetka_real_security_check.html which is the whole saved page)."""

import csv
import logging
import re

import pytest

from conftest import FakeDriver, fixture_html
from price_tracker.marketplaces import FOXTROT, ROZETKA
from price_tracker.models import ProductSnapshot, Status
from price_tracker.parser import parse_product
from price_tracker.scraper import PriceScraper
from price_tracker.storage import HISTORY_FIELDS, append_history

U = "https://www.foxtrot.com.ua/uk/shop/x.html"


def test_real_foxtrot_page_with_a_discount():
    s = parse_product(fixture_html("foxtrot_real_tv.html"), "tv", U, FOXTROT)
    assert s.status is Status.OK
    assert (s.price, s.old_price, s.discount_percent) == (22999.0, 23999.0, 4.2)
    assert (s.sku, s.seller, s.currency, s.in_stock) == ("7269842", "Foxtrot", "UAH", True)
    assert s.name == "Телевізор LG 50NU900B6LC"          # the page's real name, not the slug


def test_prices_from_the_recommendation_block_are_not_used():
    html = fixture_html("foxtrot_real_tv.html")
    assert "accessories-price" in html                      # the trap is really in the fixture
    assert parse_product(html, "tv", U, FOXTROT).price == 22999.0


def test_real_model_page_gets_a_helpful_error():
    s = parse_product(fixture_html("foxtrot_real_model_page.html"), "m", U, FOXTROT)
    assert s.status is Status.ERROR and "category or model page" in s.error


def test_sold_out_text_fallback_when_there_is_no_json_ld():
    html = "<h1>Товар</h1><div class='pdp-status'>Немає в наявності</div>"
    s = parse_product(html, "x", U, FOXTROT)
    assert s.status is Status.OK and s.in_stock is False and s.price is None


def test_real_cloudflare_page_is_blocked(settings):
    page = ("Трохи зачекайте…", fixture_html("rozetka_real_security_check.html"))
    driver = FakeDriver({ROZETKA.build_url("1"): [page] * 3})
    with PriceScraper(settings, ROZETKA, driver_factory=lambda s: driver, sleep=lambda x: None) as sc:
        assert sc.fetch("1").status is Status.BLOCKED


def test_real_cloudflare_page_is_detected_even_with_an_unexpected_title(settings):
    page = ("something else", fixture_html("rozetka_real_security_check.html"))
    driver = FakeDriver({ROZETKA.build_url("1"): [page] * 3})
    with PriceScraper(settings, ROZETKA, driver_factory=lambda s: driver, sleep=lambda x: None) as sc:
        assert sc.fetch("1").status is Status.BLOCKED          # found by the page text


# ---- debug dumps ----------------------------------------------------------------------------------

def _count(caplog, level):
    return sum(1 for r in caplog.records if "Page HTML saved" in r.getMessage() and r.levelno == level)


def test_save_html_writes_one_file_and_logs_at_info(settings, caplog):
    settings = settings.model_copy(update={"save_html": True})
    page = ("Item", fixture_html("foxtrot_real_tv.html"))
    driver = FakeDriver({FOXTROT.build_url("tv"): page})
    with caplog.at_level(logging.INFO), PriceScraper(settings, FOXTROT, driver_factory=lambda s: driver,
                                                     sleep=lambda x: None) as sc:
        assert sc.fetch("tv").status is Status.OK
    assert _count(caplog, logging.INFO) == 1 and _count(caplog, logging.WARNING) == 0


def test_a_failure_with_save_html_still_dumps_once_per_attempt(settings, caplog):
    settings = settings.model_copy(update={"save_html": True, "max_retries": 2})
    page = ("Item", fixture_html("foxtrot_real_model_page.html"))
    driver = FakeDriver({FOXTROT.build_url("m"): [page, page]})
    with caplog.at_level(logging.INFO), PriceScraper(settings, FOXTROT, driver_factory=lambda s: driver,
                                                     sleep=lambda x: None) as sc:
        assert sc.fetch("m").status is Status.ERROR
    assert _count(caplog, logging.WARNING) == 2 and _count(caplog, logging.INFO) == 0   # 2 attempts, 1 dump each


# ---- history file: schema evolution ---------------------------------------------------------------

OLD_HEADER = "scraped_at,marketplace,article,status,name,price,old_price,currency,discount_percent,in_stock,seller,url,error"
OLD_ROW = "2026-12-13T15:14:11+00:00,rozetka,591504403,ok,Item,106931.0,106931.0,UAH,0.0,True,Shop,https://x/1,"
# Written by a version that added the "sku" column but kept the old header (14 cells under 13 names):
SHIFTED_ROW = ("2026-12-13T15:47:54+00:00,foxtrot,televizoriy-lg-50nu900b6la,7269842,ok,TV,22999.0,22999.0,"
               "UAH,0.0,True,Foxtrot,https://www.foxtrot.com.ua/uk/shop/tv.html,")


def _rows(path):
    return list(csv.DictReader(path.open(encoding="utf-8")))


def test_old_history_is_migrated_and_nothing_is_lost(tmp_path):
    f = tmp_path / "h.csv"
    f.write_text(OLD_HEADER + "\n" + OLD_ROW + "\n", encoding="utf-8")
    new = ProductSnapshot("a", "foxtrot", "u", Status.OK, sku="123456", name="N", price=1.0, old_price=1.0)
    append_history([new], f)
    rows = _rows(f)
    assert tuple(csv.reader(f.open(encoding="utf-8")).__next__()) == HISTORY_FIELDS
    assert (rows[0]["article"], rows[0]["sku"], rows[0]["price"], rows[0]["seller"]) == ("591504403", "", "106931.0", "Shop")
    assert (rows[1]["article"], rows[1]["sku"], rows[1]["price"]) == ("a", "123456", "1.0")
    assert (tmp_path / "h.csv.bak").read_text(encoding="utf-8").startswith(OLD_HEADER)   # original kept


def test_shifted_rows_written_under_an_old_header_are_repaired(tmp_path):
    f = tmp_path / "h.csv"
    f.write_text(OLD_HEADER + "\n" + OLD_ROW + "\n" + SHIFTED_ROW + "\n", encoding="utf-8")
    append_history([], f)
    old, shifted = _rows(f)
    assert old["status"] == "ok" and old["sku"] == ""
    assert (shifted["article"], shifted["sku"], shifted["status"], shifted["price"], shifted["seller"]) == (
        "televizoriy-lg-50nu900b6la", "7269842", "ok", "22999.0", "Foxtrot")


def test_current_history_is_left_alone(tmp_path):
    f = tmp_path / "h.csv"
    append_history([ProductSnapshot("a", "m", "u", Status.OK, price=1.0)], f)
    append_history([ProductSnapshot("b", "m", "u", Status.OK, price=2.0)], f)
    assert [r["article"] for r in _rows(f)] == ["a", "b"] and not (tmp_path / "h.csv.bak").exists()


def test_unreadable_old_history_never_loses_the_new_rows(tmp_path, monkeypatch):
    from price_tracker import storage
    f = tmp_path / "h.csv"
    f.write_text(OLD_HEADER + "\n" + OLD_ROW + "\n", encoding="utf-8")
    monkeypatch.setattr(storage, "_migrate_history", lambda p: (_ for _ in ()).throw(OSError("locked")))
    written = append_history([ProductSnapshot("new", "m", "u", Status.OK, price=1.0)], f)
    assert written != f and [r["article"] for r in _rows(written)] == ["new"]
    assert f.read_text(encoding="utf-8").startswith(OLD_HEADER)        # the old file is untouched
