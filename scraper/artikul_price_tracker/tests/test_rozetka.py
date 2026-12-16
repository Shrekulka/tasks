import json

import pytest
from bs4 import BeautifulSoup

from conftest import fixture_html
from price_tracker.marketplaces import ROZETKA
from price_tracker.models import Status
from price_tracker.parser import availability_to_bool, extract_structured_data, parse_product

URL = "https://rozetka.com.ua/1/p1/"


def parse(name):
    return parse_product(fixture_html(name), "1", URL, ROZETKA)


def test_structured_data_path():
    s = parse("rozetka_jsonld.html")
    assert s.status is Status.OK
    assert (s.price, s.old_price, s.currency, s.in_stock) == (106931.0, 106931.0, "UAH", True)
    assert s.name.startswith("Беззеркальный фотоаппарат Fujifilm X-T50")
    assert s.seller == "Мій компʼютер"                 # extracted from <meta name=description>


def test_css_fallback_path_with_discount_and_ukrainian_stock_text():
    s = parse("rozetka_css_only.html")
    assert s.status is Status.OK
    assert (s.price, s.old_price, s.in_stock, s.currency) == (87739.0, 97989.0, True, "UAH")
    assert s.discount_percent == 10.5


def test_out_of_stock_without_price_is_ok_and_false():
    s = parse("rozetka_out_of_stock.html")
    assert s.status is Status.OK and s.in_stock is False and s.price is None


def test_unknown_layout_with_only_a_title_is_an_error():
    s = parse("rozetka_unknown_layout.html")
    assert s.status is Status.ERROR and "selectors" in s.error


def test_inconsistent_old_price_is_ignored():
    html = ("<h1>x</h1><p class='product-price__big'>1 000 ₴</p>"
            "<p class='product-price__small'>500 ₴</p>")
    s = parse_product(html, "1", URL, ROZETKA)
    assert (s.price, s.old_price, s.discount_percent) == (1000.0, 1000.0, 0.0)


@pytest.mark.parametrize("token,expected", [
    ("591504403", "591504403"),
    ("https://rozetka.com.ua/591504403/p591504403/", "591504403"),
    ("https://rozetka.com.ua/ua/fujifilm-16828923/p444271766/", "444271766"),   # digits in slug ignored
    ("https://rozetka.com.ua/ua/fujifilm-16828923/p444271766/?utm_source=x#reviews", "444271766"),
    ("https://rozetka.com.ua/photo/c80001/", None),                                # category, not a product
    ("garbage", None),
])
def test_rozetka_article_extraction(token, expected):
    assert ROZETKA.extract_article(token) == expected


def test_build_url():
    assert ROZETKA.build_url("591504403") == "https://rozetka.com.ua/591504403/p591504403/"


@pytest.mark.parametrize("value,expected", [
    ("http://schema.org/InStock", True), ("https://schema.org/OutOfStock", False),
    ("https://schema.org/SoldOut", False), ("https://schema.org/PreOrder", None), (None, None), (5, None),
])
def test_availability_mapping(value, expected):
    assert availability_to_bool(value) is expected


def _ld(data):
    return BeautifulSoup(f"<script type='application/ld+json'>{json.dumps(data)}</script>", "html.parser")


def test_structured_data_variants():
    graph = {"@graph": [{"@type": "WebSite"}, {"@type": ["Product"], "name": "A", "offers": [
        {"@type": "Offer", "price": 12.5, "priceCurrency": "UAH", "availability": "InStock",
         "seller": {"name": "S"}}]}]}
    assert extract_structured_data(_ld(graph)) == {
        "name": "A", "price": 12.5, "currency": "UAH", "in_stock": True, "seller": "S", "sku": None}
    aggregate = {"@type": "Product", "name": "B", "offers": {"@type": "AggregateOffer", "lowPrice": "99,90"}}
    assert extract_structured_data(_ld(aggregate))["price"] == 99.9


def test_broken_json_ld_is_ignored_not_fatal():
    soup = BeautifulSoup("<script type='application/ld+json'>{not json</script>", "html.parser")
    assert extract_structured_data(soup) == {}
