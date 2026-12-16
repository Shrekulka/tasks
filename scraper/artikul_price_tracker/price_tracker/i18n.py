"""Report labels. Add a language by adding one key to each dict."""

from __future__ import annotations

from dataclasses import dataclass

from .models import ProductSnapshot, Status


@dataclass(frozen=True)
class Column:
    attr: str            # key in ProductSnapshot.to_record()
    kind: str            # "text" | "money" | "percent" | "money_delta" | "percent_delta"
    headers: dict[str, str]


COLUMNS: tuple[Column, ...] = (
    Column("article", "text", {"ru": "Артикул", "en": "Article", "uk": "Артикул"}),
    Column("sku", "text", {"ru": "Код товара", "en": "Product code", "uk": "Код товару"}),
    Column("name", "text", {"ru": "Наименование", "en": "Name", "uk": "Найменування"}),
    Column("old_price", "money", {"ru": "Цена", "en": "Price", "uk": "Ціна"}),
    Column("price", "money", {"ru": "Цена со скидкой", "en": "Discounted price",
                              "uk": "Ціна зі знижкою"}),
    Column("currency", "text", {"ru": "Валюта", "en": "Currency", "uk": "Валюта"}),
    Column("discount_percent", "percent", {"ru": "Скидка, %", "en": "Discount, %",
                                           "uk": "Знижка, %"}),
    Column("previous_price", "money", {"ru": "Было (прошлый запуск)", "en": "Previous price",
                                       "uk": "Було (минулий запуск)"}),
    Column("price_change", "money_delta", {"ru": "Изменение", "en": "Change", "uk": "Зміна"}),
    Column("price_change_percent", "percent_delta", {"ru": "Изменение, %", "en": "Change, %",
                                                     "uk": "Зміна, %"}),
    Column("in_stock", "text", {"ru": "Наличие", "en": "Availability", "uk": "Наявність"}),
    Column("seller", "text", {"ru": "Продавец", "en": "Seller", "uk": "Продавець"}),
    Column("status", "text", {"ru": "Статус", "en": "Status", "uk": "Статус"}),
    Column("error", "text", {"ru": "Ошибка", "en": "Error", "uk": "Помилка"}),
    Column("scraped_at", "text", {"ru": "Время (UTC)", "en": "Time (UTC)", "uk": "Час (UTC)"}),
    Column("url", "text", {"ru": "Ссылка", "en": "URL", "uk": "Посилання"}),
)

STOCK_LABELS = {
    "ru": {True: "В наличии", False: "Нет в наличии", None: "Нет данных"},
    "en": {True: "In stock", False: "Out of stock", None: "No data"},
    "uk": {True: "В наявності", False: "Немає в наявності", None: "Немає даних"},
}

STATUS_LABELS = {
    "ru": {Status.OK: "ОК", Status.NOT_FOUND: "Не найден", Status.BLOCKED: "Блокировка",
           Status.UNREACHABLE: "Сайт недоступен", Status.ERROR: "Ошибка"},
    "en": {Status.OK: "OK", Status.NOT_FOUND: "Not found", Status.BLOCKED: "Blocked",
           Status.UNREACHABLE: "Site unreachable", Status.ERROR: "Error"},
    "uk": {Status.OK: "ОК", Status.NOT_FOUND: "Не знайдено", Status.BLOCKED: "Блокування",
           Status.UNREACHABLE: "Сайт недоступний", Status.ERROR: "Помилка"},
}


def headers(language: str) -> list[str]:
    return [c.headers[language] for c in COLUMNS]


def row(snapshot: ProductSnapshot, language: str) -> list:
    """Human-readable row for the Excel report."""
    record = snapshot.to_record()
    values = []
    for column in COLUMNS:
        value = record[column.attr]
        if column.attr == "in_stock":
            value = STOCK_LABELS[language][value]
        elif column.attr == "status":
            value = STATUS_LABELS[language][snapshot.status]
        values.append(value)
    return values
