import json

import pytest
from bs4 import BeautifulSoup

from conftest import FakeDriver, fixture_html
from price_tracker.inputs import load_articles
from price_tracker.marketplaces import FOXTROT
from price_tracker.models import Status
from price_tracker.parser import extract_structured_data, parse_product
from price_tracker.scraper import PriceScraper

URL = "https://www.foxtrot.com.ua/uk/shop/x.html"


def parse(name):
    return parse_product(fixture_html(name), "x", URL, FOXTROT)


def test_untyped_json_ld_node_is_understood():
    """A real Foxtrot page embeds {name, sku, offers:{price, priceCurrency}} - sometimes without @type."""
    s = parse("foxtrot_jsonld.html")
    assert s.status is Status.OK
    assert (s.name, s.sku, s.price, s.old_price, s.currency) == (
        "Телевизор LG 50NU900B6LA", "7269842", 21499.0, 21499.0, "UAH")
    assert s.in_stock is True and s.discount_percent == 0.0


def test_microdata_fallback_and_sku_from_page_text():
    s = parse("foxtrot_microdata.html")
    assert s.status is Status.OK
    assert (s.price, s.currency, s.in_stock) == (1608.0, "UAH", True)
    assert s.name == "Вазон LECHUZA Делтини White (14900)"
    assert s.sku == "6886583"


def test_sku_is_the_first_code_on_the_page_not_a_recommendation():
    html = fixture_html("foxtrot_jsonld.html").replace('"sku":"7269842",', "")
    s = parse_product(html, "x", URL, FOXTROT)
    assert s.sku == "7269842"                      # not 7169820 from the recommended block


def test_json_ld_without_price_is_completed_from_microdata():
    html = ("<script type='application/ld+json'>" + json.dumps(
        {"@type": "Product", "name": "N", "sku": "123456"}) + "</script>"
        "<meta itemprop='price' content='99'><h1>N</h1>")
    s = parse_product(html, "x", URL, FOXTROT)
    assert (s.name, s.sku, s.price) == ("N", "123456", 99.0)


def test_unknown_layout_is_an_error():
    s = parse("foxtrot_unknown.html")
    assert s.status is Status.ERROR and "selectors" in s.error


def test_untyped_node_without_offers_is_not_mistaken_for_a_product():
    soup = BeautifulSoup("<script type='application/ld+json'>{\"name\": \"Org\"}</script>", "html.parser")
    assert extract_structured_data(soup) == {}


@pytest.mark.parametrize("token,expected", [
    ("https://www.foxtrot.com.ua/ru/shop/televizoriy-lg-50nu900b6la.html", "televizoriy-lg-50nu900b6la"),
    ("https://www.foxtrot.com.ua/uk/shop/mobilnye_telefony_apple-iphone-18-pro.html?utm=x",
     "mobilnye_telefony_apple-iphone-18-pro"),
    ("televizoriy-lg-50nu900b6la", "televizoriy-lg-50nu900b6la"),
    ("7269842", None),                                                   # a code cannot be turned into a URL
    ("https://www.foxtrot.com.ua/uk/shop/lvov/skovorodki.html?page=17", None),
])
def test_foxtrot_article_extraction(token, expected):
    assert FOXTROT.extract_article(token) == expected


def test_foxtrot_builds_ukrainian_url_whatever_the_input_language():
    assert FOXTROT.build_url("televizoriy-lg-50nu900b6la") == \
        "https://www.foxtrot.com.ua/uk/shop/televizoriy-lg-50nu900b6la.html"


def test_numeric_codes_in_the_input_file_are_skipped_with_the_others_kept(tmp_path, caplog):
    f = tmp_path / "a.txt"
    f.write_text("7269842\nhttps://www.foxtrot.com.ua/uk/shop/a-b.html\n", encoding="utf-8")
    with caplog.at_level("WARNING"):
        assert load_articles(FOXTROT, f) == ["a-b"]
    assert "7269842" in caplog.text


def _scraper(settings, pages):
    driver = FakeDriver(pages)
    return PriceScraper(settings, FOXTROT, driver_factory=lambda s: driver,
                        sleep=lambda x: None, uniform=lambda a, b: 0.0), driver


def test_foxtrot_end_to_end_and_save_html(settings):
    settings = settings.model_copy(update={"save_html": True})
    scraper, _ = _scraper(settings, {FOXTROT.build_url("lg"): ("Item", fixture_html("foxtrot_jsonld.html"))})
    with scraper:
        snap = scraper.fetch("lg")
    assert snap.status is Status.OK and snap.price == 21499.0
    assert (settings.debug_dir / "foxtrot_lg.html").exists()        # saved although parsing succeeded


def test_html_is_not_saved_by_default_on_success(settings):
    scraper, _ = _scraper(settings, {FOXTROT.build_url("lg"): ("Item", fixture_html("foxtrot_jsonld.html"))})
    with scraper:
        assert scraper.fetch("lg").status is Status.OK
    assert not settings.debug_dir.exists()


def test_foxtrot_security_check_is_detected(settings):
    page = ("Foxtrot", "<html><body><h1>foxtrot.com.ua</h1><p>Триває перевірка безпеки</p></body></html>")
    scraper, _ = _scraper(settings, {FOXTROT.build_url("lg"): [page] * 3})
    with scraper:
        assert scraper.fetch("lg").status is Status.BLOCKED
