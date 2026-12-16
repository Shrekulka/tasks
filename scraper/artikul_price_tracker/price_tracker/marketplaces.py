"""Marketplace descriptions. Adding a site = adding data, not code.

Data for a field is looked up in this order (see parser.py):
  1. structured data embedded in the page (schema.org JSON-LD "Product") - the most stable source;
  2. the CSS selectors below (a tuple per field: the first one that matches wins);
  3. <meta> tags / text markers.
A site redesign therefore usually means appending one fallback selector here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Mapping


@dataclass(frozen=True)
class Marketplace:
    name: str
    url_template: str                       # must contain {article}
    article_pattern: str                    # regex with ONE group: article inside a URL
    ready_selectors: tuple[str, ...]        # any present  -> product page is rendered
    data_selectors: tuple[str, ...]         # any present  -> price/stock block is rendered
    selectors: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    currency: str = ""                      # fallback when the page does not state it
    use_structured_data: bool = True        # read schema.org JSON-LD first
    stock_selectors: tuple[str, ...] = ()   # elements whose TEXT says in stock / out of stock
    in_stock_markers: tuple[str, ...] = ()  # lowercase substrings
    out_of_stock_markers: tuple[str, ...] = ()
    seller_patterns: tuple[str, ...] = ()   # regexes (1 group) applied to <meta name=description>
    sku_patterns: tuple[str, ...] = ()      # regexes (1 group) applied to the page text, e.g. "Код: 123"
    bare_pattern: str = r"\d+"              # what a bare token (not a URL) must look like to be an article
    blocked_markers: tuple[str, ...] = ()   # lowercase; matched against page title
    blocked_source_markers: tuple[str, ...] = ()  # lowercase; matched against the page HTML/text
    not_found_markers: tuple[str, ...] = () # lowercase; matched against page title

    def build_url(self, article: str) -> str:
        return self.url_template.format(article=article)

    def extract_article(self, token: str) -> str | None:
        """Accept a bare article number or a product URL; return the article or None."""
        token = token.strip()
        if re.fullmatch(self.bare_pattern, token):
            return token
        match = re.search(self.article_pattern, token)
        return match.group(1) if match else None


# Generic "verify you are human" pages (Cloudflare-style). The page is localized, so its <title>
# is not always English: the text is matched too.
SECURITY_CHECK_TITLE_MARKERS = ("just a moment", "attention required", "cloudflare", "captcha",
                                "трохи зачекайте", "один момент")
SECURITY_CHECK_SOURCE_MARKERS = ("триває перевірка безпеки", "захисту від зловмисних ботів",
                                 "підтвердьте, що ви людина",
                                 "проверка безопасности", "performing security verification",
                                 "_cf_chl_opt")

# Ukrainian marketplace: reachable from Ukraine without a VPN.
# Its URL contains a slug, NOT the numeric code, so the "article" here is the slug
# (https://www.foxtrot.com.ua/uk/shop/<slug>.html); the numeric "Код" is read from the page as sku.
FOXTROT = Marketplace(
    name="foxtrot",
    url_template="https://www.foxtrot.com.ua/uk/shop/{article}.html",
    article_pattern=r"/shop/([\w\-]+)\.html",
    bare_pattern=r"[A-Za-z][\w\-]+",        # a bare slug; pure digits (a code) cannot be turned into a URL
    ready_selectors=("h1",),
    data_selectors=("script[type='application/ld+json']", ".pdp-buy-main-price"),
    selectors={
        "name": ("h1",),
        "price": (".pdp-buy-main-price", ".product-box-main_price"),
        "old_price": (".pdp-buy-main-old-price", ".pdp-fix-menu-old-price"),
    },
    currency="UAH",
    # JSON-LD "availability" is read first; this text is the fallback for the product's status block
    stock_selectors=(".pdp-heading-status", ".pdp-status"),
    out_of_stock_markers=("немає в наявності", "нет в наличии", "закінчився", "закончился",
                          "очікується", "ожидается"),
    sku_patterns=(r"Код(?: товару| товара)?:\s*(\d{4,})",),
    blocked_markers=SECURITY_CHECK_TITLE_MARKERS,
    blocked_source_markers=SECURITY_CHECK_SOURCE_MARKERS,
    not_found_markers=("страница не найдена", "сторінку не знайдено", "404"),
)

# Ukrainian marketplace: reachable from Ukraine without a VPN. The article is the number
# after "p" in the product URL (the "Код" shown on the product page).
ROZETKA = Marketplace(
    name="rozetka",
    url_template="https://rozetka.com.ua/{article}/p{article}/",
    article_pattern=r"/p(\d+)/?(?:[?#].*)?$",
    ready_selectors=("h1",),
    data_selectors=("script[type='application/ld+json']", ".product-price__big", ".status-label"),
    selectors={
        "name": ("h1",),
        "price": (".product-price__big",),
        "old_price": (".product-price__small",),
        "seller": (".product-seller__title", ".product-seller a"),
    },
    currency="UAH",
    stock_selectors=(".status-label", ".product__status"),
    in_stock_markers=("есть в наличии", "є в наявності"),
    out_of_stock_markers=("нет в наличии", "немає в наявності", "закончился", "закінчився",
                          "ожидается", "очікується"),
    seller_patterns=(r"(?:от продавца|від продавця):\s*(.+?)\s+(?:и другие|та інші)",),
    sku_patterns=(r"Код:\s*(\d{4,})",),
    blocked_markers=SECURITY_CHECK_TITLE_MARKERS,
    blocked_source_markers=SECURITY_CHECK_SOURCE_MARKERS,
    not_found_markers=("страница не найдена", "сторінку не знайдено", "404"),
)

# Russian marketplace: NOT reachable from Ukraine without a VPN/proxy.
WILDBERRIES = Marketplace(
    name="wildberries",
    url_template="https://www.wildberries.ru/catalog/{article}/detail.aspx",
    article_pattern=r"/catalog/(\d+)",
    ready_selectors=(".product-page__header-wrap", "h1.product-page__title"),
    data_selectors=(".price-block__final-price", ".sold-out-product"),
    selectors={
        "name": ("h1.product-page__title", ".product-page__title", "h1"),
        "price": ("ins.price-block__final-price", ".price-block__final-price"),
        "old_price": ("del.price-block__old-price", ".price-block__old-price"),
        "seller": (".seller-info__name", "a.seller-info__name"),
        "sold_out": ("p.sold-out-product", ".sold-out-product"),
    },
    currency="RUB",
    blocked_markers=("почти готово", "captcha", "подтвердите, что вы не робот", "access denied"),
    not_found_markers=("страница не найдена", "такой страницы нет"),
)

MARKETPLACES: dict[str, Marketplace] = {m.name: m for m in (FOXTROT, ROZETKA, WILDBERRIES)}


def get_marketplace(name: str) -> Marketplace:
    try:
        return MARKETPLACES[name.lower()]
    except KeyError:
        available = ", ".join(sorted(MARKETPLACES))
        raise ValueError(f"Unknown marketplace '{name}'. Available: {available}") from None
