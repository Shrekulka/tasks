"""Pure HTML -> ProductSnapshot logic. No browser, so it is trivially testable."""

from __future__ import annotations

import json
import re
from typing import Any, Iterable, Iterator

from bs4 import BeautifulSoup

from .marketplaces import Marketplace
from .models import ProductSnapshot, Status

# digits, optionally grouped by (nb/narrow) spaces, optional 1-2 digit decimal part
_PRICE_RE = re.compile(r"\d[\d\s\u00a0\u202f]*(?:[.,]\d{1,2})?")

_IN_STOCK = ("instock", "limitedavailability", "instoreonly", "onlineonly")
_OUT_OF_STOCK = ("outofstock", "soldout", "discontinued")


def parse_price(text: str | None) -> float | None:
    """'1 452 ₽' -> 1452.0 ; '4999₽' -> 4999.0 ; '1452,50' -> 1452.5 ; junk -> None."""
    if not text:
        return None
    match = _PRICE_RE.search(text)
    if not match:
        return None
    cleaned = re.sub(r"[\s\u00a0\u202f]", "", match.group()).replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def first_text(soup: BeautifulSoup, selectors: Iterable[str]) -> str | None:
    """Text of the first selector that matches a non-empty element."""
    for selector in selectors:
        element = soup.select_one(selector)
        if element is not None:
            text = element.get_text(" ", strip=True)
            if text:
                return text
    return None


def has_any(soup: BeautifulSoup, selectors: Iterable[str]) -> bool:
    return any(soup.select_one(selector) is not None for selector in selectors)


def meta_content(soup: BeautifulSoup, key: str) -> str | None:
    """Content of <meta property=key> or <meta name=key>."""
    tag = soup.find("meta", attrs={"property": key}) or soup.find("meta", attrs={"name": key})
    content = tag.get("content") if tag else None
    return content.strip() if content and content.strip() else None


# ---- structured data (schema.org JSON-LD) ----------------------------------------------------

def _iter_ld_nodes(data: Any) -> Iterator[dict]:
    """Flatten JSON-LD: a dict, a list of dicts, or {"@graph": [...]}."""
    if isinstance(data, list):
        for item in data:
            yield from _iter_ld_nodes(item)
    elif isinstance(data, dict):
        yield data
        yield from _iter_ld_nodes(data.get("@graph", []))


def _has_type(node: dict, wanted: str) -> bool:
    node_type = node.get("@type")
    types = node_type if isinstance(node_type, list) else [node_type]
    return wanted in types


def _is_product(node: dict) -> bool:
    """A typed schema.org Product, or an untyped node that clearly describes one (name/sku + offers)."""
    if _has_type(node, "Product"):
        return True
    return isinstance(node.get("offers"), (dict, list)) and ("sku" in node or "name" in node)


def _text_or_none(value: Any) -> str | None:
    if isinstance(value, (str, int)) and not isinstance(value, bool) and str(value).strip():
        return str(value).strip()
    return None


def _name_of(value: Any) -> str | None:
    if isinstance(value, dict):
        value = value.get("name")
    return value.strip() if isinstance(value, str) and value.strip() else None


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return parse_price(value) if isinstance(value, str) else None


def availability_to_bool(value: Any) -> bool | None:
    """'https://schema.org/InStock' -> True, '.../OutOfStock' -> False, anything else -> None."""
    if not isinstance(value, str):
        return None
    token = value.rsplit("/", 1)[-1].lower()
    if token in _IN_STOCK:
        return True
    if token in _OUT_OF_STOCK:
        return False
    return None


def extract_structured_data(soup: BeautifulSoup) -> dict:
    """Fields of the first schema.org Product in the page: name, price, currency, in_stock, seller."""
    for script in soup.select("script[type='application/ld+json']"):
        try:
            data = json.loads(script.string or script.get_text() or "")
        except ValueError:
            continue
        for node in _iter_ld_nodes(data):
            if not _is_product(node):
                continue
            offers = node.get("offers")
            if isinstance(offers, list):
                offers = next((o for o in offers if isinstance(o, dict)), None)
            offers = offers if isinstance(offers, dict) else {}
            price = _number(offers.get("price"))
            if price is None:
                price = _number(offers.get("lowPrice"))      # AggregateOffer
            return {
                "name": _name_of(node),
                "price": price,
                "currency": offers.get("priceCurrency") if isinstance(offers.get("priceCurrency"), str) else None,
                "in_stock": availability_to_bool(offers.get("availability")),
                "seller": _name_of(offers.get("seller")),
                "sku": _text_or_none(node.get("sku")),
            }
    return {}


def extract_microdata(soup: BeautifulSoup) -> dict:
    """Fallback when there is no usable JSON-LD: itemprop microdata and og/product <meta> tags."""
    def value(*selectors: str) -> str | None:
        for selector in selectors:
            element = soup.select_one(selector)
            if element is not None:
                found = element.get("content") or element.get("href") or element.get_text(" ", strip=True)
                if found:
                    return found.strip()
        return None

    price = _number(value("[itemprop='price']", "meta[property='product:price:amount']",
                          "meta[property='og:price:amount']"))
    if price is None:
        return {}
    return {
        "name": None,
        "price": price,
        "currency": value("[itemprop='priceCurrency']", "meta[property='product:price:currency']",
                          "meta[property='og:price:currency']"),
        "in_stock": availability_to_bool(value("[itemprop='availability']")),
        "seller": None,
        "sku": value("[itemprop='sku']"),
    }


def _merge(primary: dict, fallback: dict) -> dict:
    """Values of `primary` win; None values fall back to `fallback`."""
    keys = primary.keys() | fallback.keys()
    return {key: primary.get(key) if primary.get(key) is not None else fallback.get(key) for key in keys}


# ---- text helpers ---------------------------------------------------------------------------

def _stock_from_text(soup: BeautifulSoup, mp: Marketplace) -> bool | None:
    text = " ".join(el.get_text(" ", strip=True)
                    for selector in mp.stock_selectors for el in soup.select(selector)).lower()
    if not text:
        return None
    if any(marker in text for marker in mp.out_of_stock_markers):   # check first: "нет в наличии"
        return False
    if any(marker in text for marker in mp.in_stock_markers):
        return True
    return None


def _sku_from_text(soup: BeautifulSoup, mp: Marketplace) -> str | None:
    """First match wins: on product pages the main product's code comes before recommendations."""
    if not mp.sku_patterns:
        return None
    text = soup.get_text(" ", strip=True)
    for pattern in mp.sku_patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(1)
    return None


def _seller_from_meta(soup: BeautifulSoup, mp: Marketplace) -> str | None:
    description = meta_content(soup, "description") or meta_content(soup, "og:description")
    if not description:
        return None
    for pattern in mp.seller_patterns:
        match = re.search(pattern, description, re.IGNORECASE)
        if match:
            return match.group(1).strip()
    return None


# ---- main entry -----------------------------------------------------------------------------

def parse_product(html: str, article: str, url: str, marketplace: Marketplace) -> ProductSnapshot:
    soup = BeautifulSoup(html, "html.parser")
    sel = marketplace.selectors
    sd = (_merge(extract_structured_data(soup), extract_microdata(soup))
          if marketplace.use_structured_data else {})

    name = sd.get("name") or first_text(soup, sel.get("name", ())) or meta_content(soup, "og:title")

    price = sd.get("price")
    if price is None:
        price = parse_price(first_text(soup, sel.get("price", ())))
    old_price = parse_price(first_text(soup, sel.get("old_price", ())))
    if price is not None and old_price is not None and old_price < price:
        old_price = None                      # inconsistent selectors -> treat as "no discount"
    if old_price is None:
        old_price = price                     # no discount -> list price equals current price

    # Stock, strongest evidence first: explicit "sold out" marker, structured availability,
    # status text, a visible price. Nothing at all -> None ("unknown"), never a guess.
    if has_any(soup, sel.get("sold_out", ())):
        in_stock: bool | None = False
    elif sd.get("in_stock") is not None:
        in_stock = sd["in_stock"]
    elif (text_stock := _stock_from_text(soup, marketplace)) is not None:
        in_stock = text_stock
    elif price is not None:
        in_stock = True
    else:
        in_stock = None

    # A page is "parsed" only if it tells us a price or that the item is sold out.
    if price is None and in_stock is not False:
        reason = ("page rendered but no price or stock info found (selectors may be outdated)" if sd else
                  "page rendered but no product data found: this may be a category or model page "
                  "(use a link to one specific product) or the selectors may be outdated")
        return ProductSnapshot(article=article, marketplace=marketplace.name, url=url,
                               status=Status.ERROR, error=reason)

    return ProductSnapshot(
        article=article, marketplace=marketplace.name, url=url, status=Status.OK,
        sku=sd.get("sku") or _sku_from_text(soup, marketplace),
        name=name, price=price, old_price=old_price, in_stock=in_stock,
        seller=sd.get("seller") or first_text(soup, sel.get("seller", ())) or _seller_from_meta(soup, marketplace),
        currency=sd.get("currency") or marketplace.currency or None,
    )
