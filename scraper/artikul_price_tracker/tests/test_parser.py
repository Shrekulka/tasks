import pytest

from conftest import fixture_html
from price_tracker.marketplaces import WILDBERRIES
from price_tracker.models import Status
from price_tracker.parser import parse_price, parse_product

URL = "https://example/1"


@pytest.mark.parametrize("text,expected", [
    ("1\u00a0452\u00a0₽", 1452.0),
    ("4999₽", 4999.0),
    ("350,50 ₽", 350.5),
    ("1 234 567 ₽", 1234567.0),
    ("", None), (None, None), ("Нет цены", None),
])
def test_parse_price(text, expected):
    assert parse_price(text) == expected


def test_discount_product():
    s = parse_product(fixture_html("product_discount.html"), "1", URL, WILDBERRIES)
    assert s.status is Status.OK
    assert (s.name, s.price, s.old_price, s.in_stock, s.seller) == (
        "Свитер Reima Johtaen", 1452.0, 4999.0, True, "Reima Official")
    assert s.discount_percent == 71.0


def test_no_discount_old_price_equals_price():
    s = parse_product(fixture_html("product_no_discount.html"), "2", URL, WILDBERRIES)
    assert (s.price, s.old_price, s.discount_percent) == (350.5, 350.5, 0.0)


def test_sold_out_has_no_price_but_is_ok():
    s = parse_product(fixture_html("product_sold_out.html"), "3", URL, WILDBERRIES)
    assert s.status is Status.OK and s.in_stock is False and s.price is None


def test_unknown_layout_is_an_error_not_silent_garbage():
    s = parse_product(fixture_html("unknown_layout.html"), "4", URL, WILDBERRIES)
    assert s.status is Status.ERROR and "selectors" in s.error
